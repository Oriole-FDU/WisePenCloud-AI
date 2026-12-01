#!/usr/bin/env python3
"""把短时 HLS 视频区间物化为本地视频、音轨、逐秒帧和索引清单"""
from __future__ import annotations

import ipaddress
import json
import shutil
import socket
import subprocess
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

# 输入区间最长两分钟
MAX_INTERVAL_MS = 120_000

# 限制单次处理的媒体分片数量，避免异常输入触发大量网络请求
MAX_SEGMENTS = 64

# init 和全部 m4s 分片合计最多下载 64 MiB
MAX_SOURCE_BYTES = 64 * 1024 * 1024

# 每秒生成一帧，两分钟区间最多生成 120 张图
MAX_FRAME_COUNT = 120

DOWNLOAD_TIMEOUT_SECONDS = 30
FFMPEG_TIMEOUT_SECONDS = 180


# HLS 签名 URL 来自工具输入，下载器只允许访问校验后的原始地址
# 禁止跟随重定向可以避免公开地址把请求转向未经校验的内网地址
class NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        raise HTTPError(request.full_url, code, "redirect rejected", headers, fp)


def fail(message: str) -> None:
    raise RuntimeError(message)


# validate_signed_url 检查 init 和 m4s 的短时签名 URL 是否可由沙箱安全下载
# 这里只接受没有用户信息、非标准端口和 fragment 的 HTTPS URL，并拒绝解析到私网、回环或保留地址的主机
# DNS 校验与禁止重定向共同约束实际下载目标，避免模型提供的 JSON 把下载器变成任意网络请求入口
def validate_signed_url(value: object) -> str:
    if not isinstance(value, str) or len(value) > 8192:
        fail("invalid signed segment URL")
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        fail("segment URL must be an HTTPS URL without embedded credentials")
    if parsed.port not in (None, 443) or parsed.fragment:
        fail("segment URL has an unsupported port or fragment")
    try:
        # 检查域名当前解析出的全部地址，只要包含一个非公网地址就拒绝
        addresses = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise RuntimeError("segment URL host cannot be resolved") from exc
    if not addresses:
        fail("segment URL host has no addresses")
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            fail("segment URL resolves to a non-public address")
    return value


# read_source 读取 Skill 写入工作区的 sources.json，并在发起下载前验证整个分片时间轴
# 输入中的 requested_start_ms 和 requested_end_ms 是用户要求的精确半开区间
# selected_start_ms 和 segments 则按 HLS 分片边界向两侧扩展，例如：
#
#   requested interval: [10500, 13500)
#   selected segments:  [8000, 12000), [12000, 16000)
#
# 脚本必须下载两个完整分片，随后让 FFmpeg 从本地 HLS 起点 8000ms 跳过 2500ms，并输出 3000ms
# 每个 segment 同时携带毫秒范围和原始 EXTINF 小数秒，前者用于覆盖关系校验，后者用于重建 HLS playlist
#
# source_path 必须位于 output_dir 内，处理完成或失败后脚本都会删除它，避免签名 URL 留在工作区
def read_source(source_path: Path, output_dir: Path) -> dict:
    source = source_path.resolve()
    output = output_dir.resolve()
    try:
        # 限定输入文件与本次分析输出使用同一目录，确保清理范围明确
        source.relative_to(output)
    except ValueError as exc:
        raise RuntimeError("source JSON must be inside the analysis output directory") from exc
    payload = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        fail("source JSON must contain an object")
    start_ms = payload.get("requested_start_ms")
    end_ms = payload.get("requested_end_ms")
    selected_start_ms = payload.get("selected_start_ms")
    segments = payload.get("segments")
    if any(type(value) is not int for value in (start_ms, end_ms, selected_start_ms)):
        fail("source JSON has invalid interval values")
    if start_ms < 0 or end_ms <= start_ms or end_ms - start_ms > MAX_INTERVAL_MS:
        fail("requested interval is invalid or exceeds 120 seconds")
    if selected_start_ms < 0 or selected_start_ms > start_ms:
        fail("selected HLS interval does not cover requested start")
    if not isinstance(segments, list) or not 1 <= len(segments) <= MAX_SEGMENTS:
        fail("source JSON has an invalid HLS segment count")
    if not isinstance(payload.get("init_url"), str):
        fail("source JSON has no HLS init URL")
    validate_signed_url(payload["init_url"])

    # expected_start 从首个分片起点向后推进，用于确认所有分片首尾连续且没有缺口或重叠
    expected_start = selected_start_ms
    normalized_segments = []
    for item in segments:
        if not isinstance(item, dict):
            fail("source JSON contains an invalid segment")
        index = item.get("index")
        segment_start = item.get("start_ms")
        segment_end = item.get("end_ms")
        duration_ms = item.get("duration_ms")
        duration_seconds = item.get("duration_seconds")
        if any(type(value) is not int for value in (index, segment_start, segment_end, duration_ms)):
            fail("source JSON contains invalid segment timing")
        try:
            # duration_seconds 来自原始 EXTINF，使用 Decimal 保留 playlist 中的小数精度
            exact_duration = Decimal(duration_seconds)
        except (InvalidOperation, TypeError):
            fail("source JSON contains an invalid EXTINF duration")
        if exact_duration <= 0:
            fail("source JSON contains a non-positive EXTINF duration")
        if index < 0 or segment_start != expected_start or segment_end <= segment_start:
            fail("HLS segment timeline is not contiguous")
        if duration_ms != segment_end - segment_start:
            fail("HLS segment duration does not match its time range")
        # 只把完成类型、时间轴和 URL 校验的字段带入后续下载与 playlist 重建
        normalized_segments.append({
            "index": index,
            "start_ms": segment_start,
            "end_ms": segment_end,
            "duration_ms": duration_ms,
            "duration_seconds": format(exact_duration, "f"),
            "url": validate_signed_url(item.get("url")),
        })
        expected_start = segment_end
    # 最后一个已选分片的终点必须覆盖请求区间的排他结束位置
    if expected_start < end_ms:
        fail("selected HLS segments do not cover requested end")

    payload["segments"] = normalized_segments
    return payload


# download 下载单个 init 或 m4s 对象，并返回实际写入字节数
# remaining_bytes 是本次分析尚可使用的总下载预算，既检查 Content-Length，也在流式读取过程中再次计数
# 响应没有 Content-Length 或声明值不可信时，流式计数仍能阻止实际下载量超过限制
def download(url: str, destination: Path, remaining_bytes: int) -> int:
    request = Request(url, headers={"User-Agent": "WisePenVideoAnalysis/1.0"})
    opener = build_opener(NoRedirectHandler())
    written = 0
    try:
        with opener.open(request, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response, destination.open("wb") as target:
            content_length = response.headers.get("Content-Length")
            if content_length is not None and int(content_length) > remaining_bytes:
                fail("selected HLS data exceeds the download limit")
            # 分块写入文件，避免把整个媒体对象读入 Python 内存
            while chunk := response.read(1024 * 1024):
                written += len(chunk)
                if written > remaining_bytes:
                    fail("selected HLS data exceeds the download limit")
                target.write(chunk)
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
        # 下载失败时删除不完整文件，防止后续 FFmpeg 误读残缺对象
        destination.unlink(missing_ok=True)
        raise RuntimeError("failed to download a selected HLS object") from exc
    if written == 0:
        destination.unlink(missing_ok=True)
        fail("selected HLS object is empty")
    return written


def frame_timestamps(start_ms: int, end_ms: int) -> list[int]:
    """Return the absolute source timestamps represented by the one-Hz frame set."""
    if start_ms < 0 or end_ms <= start_ms or end_ms - start_ms > MAX_INTERVAL_MS:
        fail("requested frame interval is invalid or exceeds 120 seconds")
    return list(range(start_ms, end_ms, 1000)) or [start_ms]


def create_contact_sheet(frames: list[dict], output_dir: Path) -> str | None:
    if not frames:
        return None
    from PIL import Image, ImageDraw

    columns = min(5, len(frames))
    rows = (len(frames) + columns - 1) // columns
    cell_width = 256
    image_height = 144
    label_height = 24
    sheet = Image.new("RGB", (columns * cell_width, rows * (image_height + label_height)), "white")
    draw = ImageDraw.Draw(sheet)
    for index, frame in enumerate(frames):
        with Image.open(output_dir / frame["path"]) as source:
            thumbnail = source.convert("RGB")
            thumbnail.thumbnail((cell_width, image_height))
            left = index % columns * cell_width + (cell_width - thumbnail.width) // 2
            top = index // columns * (image_height + label_height) + (image_height - thumbnail.height) // 2
            sheet.paste(thumbnail, (left, top))
        label_top = index // columns * (image_height + label_height) + image_height + 4
        draw.text((index % columns * cell_width + 6, label_top), frame["timestamp_label"], fill="black")
    path = output_dir / "frames" / "index.jpg"
    sheet.save(path, format="JPEG", quality=85, optimize=True)
    return path.relative_to(output_dir).as_posix()


def run_ffmpeg(command: list[str]) -> None:
    try:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=FFMPEG_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("FFmpeg timed out while preparing video analysis material") from exc
    if result.returncode != 0:
        # FFmpeg's stderr may echo the signed URLs embedded in the local manifest.
        raise RuntimeError("FFmpeg failed while preparing video analysis material")


# main 按以下顺序把远程 HLS 区间物化为模型可使用的本地素材：
#
# 1. 读取并校验 sources.json 中的请求区间、init URL、分片 URL 和连续时间轴
# 2. 下载 init 和与请求区间相交的 m4s 分片
# 3. 使用本地相对路径重建一份 VOD media playlist，FFmpeg 不再直接访问远程签名 URL
# 4. 从分片边界覆盖范围中精确裁出用户请求区间，并重新编码为 clip.mp4
# 5. clip 存在音轨时额外生成单声道 16kHz PCM audio.wav
# 6. 从 clip 起点开始每秒生成一张帧图，再把相对秒数映射回原视频绝对时间
# 7. 生成联系表和 manifest.json，最后删除 sources.json 与下载的 HLS 临时文件
#
# 命令接收两个参数：sources.json 路径和本次分析输出目录
# sources.json 必须位于输出目录中，最终保留 clip.mp4、可选 audio.wav、frames 和 manifest.json
def main() -> int:
    if len(sys.argv) != 3:
        print("usage: materialize_segment.py SOURCE_JSON OUTPUT_DIR", file=sys.stderr)
        return 2

    source_path = Path(sys.argv[1])
    output_dir = Path(sys.argv[2])
    # input 目录只保存本次下载的 HLS 对象和本地 playlist，成功或失败后都会删除
    input_dir = output_dir / "input"
    frames_dir = output_dir / "frames"
    try:
        payload = read_source(source_path, output_dir)
        start_ms = payload["requested_start_ms"]
        end_ms = payload["requested_end_ms"]
        selected_start_ms = payload["selected_start_ms"]
        selected_end_ms = payload["selected_end_ms"]
        # selected_start/end 描述完整分片覆盖范围，requested_start/end 描述最终 clip 的精确范围
        expected_selected_end = payload["segments"][-1]["end_ms"]
        if selected_end_ms != expected_selected_end or selected_end_ms < end_ms:
            fail("selected HLS interval does not cover requested end")

        output_dir.mkdir(parents=True, exist_ok=True)
        input_dir.mkdir(parents=True, exist_ok=True)
        frames_dir.mkdir(parents=True, exist_ok=True)
        # fMP4 分片不能独立解码，先下载包含容器和轨道元数据的 init 文件
        source_bytes = download(payload["init_url"], input_dir / "init.mp4", MAX_SOURCE_BYTES)

        # 使用本地文件名重建 media playlist，避免把签名 URL 交给 FFmpeg 或写入最终输出
        playlist_lines = [
            "#EXTM3U",
            "#EXT-X-VERSION:7",
            "#EXT-X-PLAYLIST-TYPE:VOD",
            "#EXT-X-INDEPENDENT-SEGMENTS",
            # TARGETDURATION 必须是大于等于最长分片时长的整数秒
            f"#EXT-X-TARGETDURATION:{max(1, max((segment['duration_ms'] + 999) // 1000 for segment in payload['segments']))}",
            '#EXT-X-MAP:URI="init.mp4"',
        ]
        expected_start = selected_start_ms
        for segment_number, segment in enumerate(payload["segments"]):
            if segment["start_ms"] != expected_start:
                fail("HLS segment selection has a gap or overlap")
            # 本地文件名不保留远程对象名和查询参数，顺序由 segment_number 明确表达
            local_name = f"segment-{segment_number:03d}.m4s"
            source_bytes += download(
                segment["url"],
                input_dir / local_name,
                MAX_SOURCE_BYTES - source_bytes,
            )
            # EXTINF 使用工具解析出的原始小数秒，避免毫秒取整后改变 HLS 时间轴
            playlist_lines.extend([f"#EXTINF:{segment['duration_seconds']},", local_name])
            expected_start = segment["end_ms"]
        if source_bytes > MAX_SOURCE_BYTES:
            fail("selected HLS data exceeds the download limit")
        playlist_lines.append("#EXT-X-ENDLIST")
        playlist_path = input_dir / "selected.m3u8"
        playlist_path.write_text("\n".join(playlist_lines) + "\n", encoding="utf-8")

        # 本地 playlist 的时间零点是 selected_start_ms，请求起点相对它的偏移为 start_ms - selected_start_ms
        # -ss 放在 -i 之后会先解码再定位，速度慢于输入前 seek，但能避开关键帧限制并得到更准确的起点
        # -t 始终使用用户请求区间长度，不能使用完整分片覆盖范围
        # 视频重新编码为 H.264 以消除分片边界和时间戳差异，音轨存在时重新编码为 AAC，不存在时由 0:a? 允许继续处理
        # +faststart 把 MP4 元数据移到文件开头，使导出 URL 可以在文件下载完成前开始读取
        clip_path = output_dir / "clip.mp4"
        run_ffmpeg([
            "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(playlist_path),
            "-ss", f"{(start_ms - selected_start_ms) / 1000:.3f}",
            "-t", f"{(end_ms - start_ms) / 1000:.3f}",
            "-map", "0:v:0", "-map", "0:a?",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-movflags", "+faststart",
            str(clip_path),
        ])

        # 视频可能没有音轨，先用 ffprobe 读取流类型，再决定是否生成 audio.wav
        # 不能直接执行必选音轨的 FFmpeg 命令，否则无音轨视频会让整个视觉分析流程失败
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "json", str(clip_path)],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if probe.returncode != 0:
            fail("FFprobe could not inspect the prepared clip")
        streams = json.loads(probe.stdout).get("streams", [])
        has_audio = any(stream.get("codec_type") == "audio" for stream in streams)
        audio_path: str | None = None
        if has_audio:
            # 统一输出 16kHz 单声道 16bit PCM WAV，便于后续语音处理工具直接使用
            audio_file = output_dir / "audio.wav"
            run_ffmpeg([
                "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(clip_path), "-vn", "-ac", "1", "-ar", "16000",
                "-c:a", "pcm_s16le", str(audio_file),
            ])
            audio_path = audio_file.relative_to(output_dir).as_posix()

        # 帧时间戳使用原视频绝对时间 start_ms + n * 1000，并要求 timestamp_ms < end_ms
        # FFmpeg 则从已经精确裁剪的 clip 时间零点开始按 1fps 抽图，两组序列按相同索引一一对应
        # 合法的正区间始终包含 start_ms，因此不足一秒的区间也会生成一张起点帧
        timestamps = frame_timestamps(start_ms, end_ms)
        if len(timestamps) > MAX_FRAME_COUNT:
            fail("requested interval produces too many frames")
        sequence_pattern = frames_dir / "frame-%03d.jpg"
        run_ffmpeg([
            "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(clip_path),
            # fps 固定每秒一帧，scale 只缩小超过 1280px 的画面并保持宽高比
            "-vf", "fps=1:start_time=0,scale=w='min(1280,iw)':h=-2",
            "-frames:v", str(len(timestamps)), "-start_number", "0", "-q:v", "3",
            str(sequence_pattern),
        ])
        # 临时序号文件按名称排序后必须与预先计算的绝对时间戳数量完全一致
        generated_frames = sorted(frames_dir.glob("frame-*.jpg"))
        if len(generated_frames) != len(timestamps):
            fail("FFmpeg did not generate the expected one-frame-per-second set")
        frames = []
        for second, (frame_path, timestamp_ms) in enumerate(zip(generated_frames, timestamps, strict=True)):
            # 文件名同时保存区间内秒序号和原视频绝对毫秒，查看单张图片时无需依赖列表顺序推断时间
            frame_name = f"sec-{second:03d}__at-{timestamp_ms:012d}ms.jpg"
            renamed_path = frames_dir / frame_name
            frame_path.rename(renamed_path)
            frames.append({
                "offset_second": second,
                "timestamp_ms": timestamp_ms,
                "timestamp_label": f"{timestamp_ms // 60000:02d}:{(timestamp_ms // 1000) % 60:02d}.{timestamp_ms % 1000:03d}",
                "path": renamed_path.relative_to(output_dir).as_posix(),
            })

        # 联系表提供整个区间的视觉概览，模型根据概览、转写命中和用户问题再选择需要查看的原始帧
        contact_sheet_path = create_contact_sheet(frames, output_dir)

        # manifest.json 是后续步骤唯一需要读取的本地索引
        # selected_segment_start/end 记录下载分片的覆盖范围，requested_start/end 和 duration_ms 记录精确输出区间
        # frames 中的 timestamp_ms 与 timestamp_label 均使用原视频绝对时间，path 使用 output_dir 相对路径
        manifest = {
            "resource_id": payload["resource_id"],
            "requested_start_ms": start_ms,
            "requested_end_ms": end_ms,
            "selected_segment_start_ms": selected_start_ms,
            "selected_segment_end_ms": selected_end_ms,
            # clip 起点在首个已选分片中的偏移，保留该值用于核对裁剪位置
            "input_offset_ms": start_ms - selected_start_ms,
            "duration_ms": end_ms - start_ms,
            "rendition": payload["rendition"],
            "source_bytes_downloaded": source_bytes,
            "clip_path": clip_path.relative_to(output_dir).as_posix(),
            "audio_path": audio_path,
            "frame_interval_ms": 1000,
            "contact_sheet_path": contact_sheet_path,
            "frames": frames,
        }
        # ensure_ascii=False 保留时间索引之外可能出现的中文元数据，indent=2 便于模型按需读取
        (output_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        # 成功后立即删除含签名 URL 的 sources.json 和下载的 HLS 对象，只保留可交付分析素材
        source_path.unlink(missing_ok=True)
        shutil.rmtree(input_dir, ignore_errors=True)
        print(json.dumps({
            "status": "READY",
            "manifest_path": (output_dir / "manifest.json").as_posix(),
            "clip_path": clip_path.as_posix(),
            "audio_path": (output_dir / audio_path).as_posix() if audio_path else None,
            "frame_count": len(frames),
            "source_bytes_downloaded": source_bytes,
        }, ensure_ascii=False))
        return 0
    except Exception as exc:
        # 失败路径同样清理签名 URL 和可能不完整的 HLS 文件，已生成的输出素材留给上层删除整个分析目录
        shutil.rmtree(input_dir, ignore_errors=True)
        source_path.unlink(missing_ok=True)
        print(f"video materialization failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
