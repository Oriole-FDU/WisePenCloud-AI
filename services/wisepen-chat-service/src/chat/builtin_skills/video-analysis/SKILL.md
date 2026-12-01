---
name: video-analysis
description: Analyze a precise interval of the current WisePen video using its audio transcript and selected one-frame-per-second images. Use when the user asks what is said, shown, demonstrated, or changed during a timestamped video interval of at most 120 seconds.
---

# 视频区间分析

本 Skill 只分析 WisePen 中现有视频的一个明确区间。讯飞工具只转写音频或视频文件中的**音轨**；画面理解由当前视觉模型基于实际查看过的帧完成，两者不可混淆。

## 必要输入

开始前必须得到：

- 当前视频的 `resourceId`；优先使用当前资源上下文，不确定时询问用户，不猜测。
- 明确的半开区间 `[startMs, endMs)`，单位毫秒，满足 `0 <= startMs < endMs` 且不超过 120 秒。用户未给出边界时先询问，不自行扩大范围。
- 用户希望回答的问题。

## 工作流

1. 调用 `get_video_segment_sources(resource_id, start_ms, end_ms)`。返回值中的签名 URL 可以写入沙箱输入，但不得复制到聊天回复、日志说明或最终答案。
2. 在沙箱工作区创建唯一临时目录 `<analysis_dir>`，用 `sandbox_write_file` 将工具的**完整结构化 JSON 结果**原样写入 `<analysis_dir>/sources.json`。不要改写分片时间或 URL。
3. 用 `sandbox_execute_command` 运行：

   ```bash
   python3 /builtin_scripts/video/materialize_segment.py '<analysis_dir>/sources.json' '<analysis_dir>'
   ```

4. 用 `sandbox_read_file` 读取 `<analysis_dir>/manifest.json`。确认 `duration_ms`、`frame_interval_ms`、`frames`、`clip_path` 和 `audio_path`；如果脚本失败，不要绕过校验或改为下载整段视频。
5. 调用 `sandbox_download_file` 导出 `<analysis_dir>/clip.mp4`，保留回执中的 `download_url` 和 `size`。这是供讯飞读取的临时导出，不要把 URL 当作用户下载交付链接主动展示。
6. 若 `audio_path` 非空，调用 `iflytek_transcribe_audio_track` 转写导出的 `clip.mp4`：
   - `duration_ms` 使用 manifest 的 `duration_ms`。
   - `timeline_offset_ms` 使用 manifest 的 `requested_start_ms`，因此返回段落时间已经是原视频绝对时间。
   - `file_name` 使用 `clip.mp4`，`file_size` 使用 `sandbox_download_file` 回执的 `size`。
   - `download_url` 长度不超过 512 个字符时先选 `upload_mode="url"`；超过 512 时直接选 `upload_mode="stream"`。
   - URL 模式因讯飞拉取失败时，可以由你明确重试一次 `stream`；工具本身不会自动创建第二个订单。
   - 若 `audio_path` 为空，跳过转写并明确该区间没有可转写音轨。
7. 先用 `sandbox_view_image` 查看 manifest 的 `contact_sheet_path`，结合 transcript 和用户问题决定要查看哪些 `frames[].path`；再逐张调用 `sandbox_view_image`。不要机械地查看全部帧。
8. 综合讯飞 transcript、实际查看的帧、各自绝对 `timestamp_ms` 与用户问题作答。最后用 `sandbox_execute_command` 删除整个 `<analysis_dir>`；即使中途失败，也应尽力清理。

## 选帧规则

- 概览问题：在区间内均匀选取代表帧，再对明显变化处加看。
- 指定时间点：查看该秒以及相邻秒，边界外不取。
- transcript 命中：查看对应绝对时间附近的帧。
- 动作、切换、变化：查看连续的每秒帧以比较前后。
- 幻灯片、代码、字幕或小字：围绕视觉变化查看多帧，必要时裁剪后再看。
- 区间不足一秒时仍会有一张位于 `startMs` 的帧。

只能陈述实际查看过的帧所支持的视觉事实。未查看的秒只能依据 transcript 讨论音轨内容，不能推断画面。回答中用原视频绝对时间定位证据，并在音轨与画面冲突或不确定时分别说明。
