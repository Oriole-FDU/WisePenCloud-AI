from copy import deepcopy
from typing import Any


_SELECTED = "__selected__"


def _project_json_schema(schema: Any, path_tree: dict[str, Any]) -> dict[str, Any] | None:
    """按照路径树递归裁剪 JSON Schema 的 properties"""
    if not isinstance(schema, dict):
        return None

    # 选择对象路径表示保留整个子树，例如 /thinking 会完整保留其 oneOf 分支
    if path_tree.get(_SELECTED):
        return deepcopy(schema)

    properties = schema.get("properties")
    if not isinstance(properties, dict):
        # oneOf 等联合结构不能安全地按叶子裁剪，只允许从其父属性整体选中
        return None

    projected_properties: dict[str, Any] = {}
    for name, child_tree in path_tree.items():
        if name == _SELECTED or name not in properties:
            continue
        projected = _project_json_schema(properties[name], child_tree)
        if projected is not None:
            projected_properties[name] = projected

    # 保留 type、additionalProperties 等约束，只重建 properties 和 required
    projected_schema = {
        key: deepcopy(value)
        for key, value in schema.items()
        if key not in {"properties", "required"}
    }
    projected_schema["properties"] = projected_properties

    required = schema.get("required")
    if isinstance(required, list):
        # 被裁掉的字段不能继续留在 required 中，否则投影后的 Schema 会自相矛盾
        projected_required = [name for name in required if name in projected_properties]
        if projected_required:
            projected_schema["required"] = projected_required

    return projected_schema


def _project_defaults(values: Any, path_tree: dict[str, Any]) -> Any:
    """使用同一棵路径树递归裁剪 Provider 默认值"""
    if path_tree.get(_SELECTED):
        return deepcopy(values)
    if not isinstance(values, dict):
        return None

    projected: dict[str, Any] = {}
    for name, child_tree in path_tree.items():
        if name == _SELECTED or name not in values:
            continue
        value = _project_defaults(values[name], child_tree)
        if value is not None:
            projected[name] = value
    return projected


def project_runtime_options_manifest(
    manifest: dict[str, Any],
    supported_paths: list[str] | None,
) -> dict[str, Any]:
    """按模型映射的运行时参数白名单投影 Provider manifest

    None 保留 Provider 的全部配置，空数组表示不支持任何运行时参数
    普通 object 可以选择叶子路径；包含 oneOf 等联合结构的属性必须选择整个对象路径
    非法或已经过期的路径会被忽略
    """
    if supported_paths is None:
        # 兼容没有白名单字段的旧映射，并隔离调用方对返回值的修改
        return deepcopy(manifest)

    source_schema = manifest.get("json_schema") or {}
    selected_paths: set[str] = set()
    path_tree: dict[str, Any] = {}

    for path in supported_paths:
        if not isinstance(path, str) or not path.startswith("/"):
            continue

        # 按 RFC 6901 解码 JSON Pointer
        # 根路径和空路径段都不是合法配置项
        raw_parts = path[1:].split("/")
        if not raw_parts or any(not part for part in raw_parts):
            continue
        parts = [part.replace("~1", "/").replace("~0", "~") for part in raw_parts]

        # 沿 Provider Schema 校验路径
        # 联合结构没有直接 properties，不能继续向下裁剪
        current_schema: Any = source_schema
        valid = True
        for index, part in enumerate(parts):
            properties = current_schema.get("properties") if isinstance(current_schema, dict) else None
            if not isinstance(properties, dict) or part not in properties:
                valid = False
                break
            current_schema = properties[part]
            if index < len(parts) - 1 and (
                not isinstance(current_schema, dict)
                or not isinstance(current_schema.get("properties"), dict)
            ):
                valid = False
                break
        if not valid:
            continue

        # 重新编码规范化后的 Pointer，供 ui_schema 的 order 和 fields 共用
        normalized_path = "/" + "/".join(
            part.replace("~", "~0").replace("/", "~1") for part in parts
        )
        selected_paths.add(normalized_path)

        # 路径树让 Schema 与 defaults 使用完全相同的递归裁剪边界
        node = path_tree
        for part in parts:
            node = node.setdefault(part, {})
        node[_SELECTED] = True

    json_schema = _project_json_schema(source_schema, path_tree) or {
        "type": "object",
        "additionalProperties": False,
        "properties": {},
    }
    defaults = _project_defaults(manifest.get("defaults") or {}, path_tree)

    source_ui_schema = manifest.get("ui_schema")
    source_ui_schema = source_ui_schema if isinstance(source_ui_schema, dict) else {}
    projected_ui_schema = {
        key: deepcopy(value)
        for key, value in source_ui_schema.items()
        if key not in {"order", "fields"}
    }

    # 父分组和被整体选择对象的子字段都属于相关 UI 元数据，需要一并保留
    def is_related_ui_path(path: str) -> bool:
        normalized = path.rstrip("/")
        return normalized in selected_paths or any(
            selected.startswith(f"{normalized}/") or normalized.startswith(f"{selected}/")
            for selected in selected_paths
        )

    projected_ui_schema["order"] = [
        path
        for path in source_ui_schema.get("order") or []
        if isinstance(path, str) and is_related_ui_path(path)
    ]
    projected_ui_schema["fields"] = {
        path: deepcopy(config)
        for path, config in (source_ui_schema.get("fields") or {}).items()
        if isinstance(path, str) and is_related_ui_path(path)
    }

    # schema、defaults、ui_schema 作为一个整体投影，保证前端展示与后端校验一致
    return {
        **{
            key: deepcopy(value)
            for key, value in manifest.items()
            if key not in {"json_schema", "defaults", "ui_schema"}
        },
        "json_schema": json_schema,
        "defaults": defaults if isinstance(defaults, dict) else {},
        "ui_schema": projected_ui_schema,
    }
