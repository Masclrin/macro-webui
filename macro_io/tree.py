from typing import Any, Dict, List


def build_macro_tree(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    root = {"name": "宏", "path": "宏", "folders": {}, "files": []}

    for item in items:
        rel = str(item.get("path", "")).strip().replace("\\", "/")
        if not rel:
            continue

        parts = [part for part in rel.split("/") if part]
        if not parts:
            continue

        node = root
        current_parts: List[str] = []
        for part in parts[:-1]:
            current_parts.append(part)
            folders = node["folders"]
            if part not in folders:
                folders[part] = {
                    "name": part,
                    "path": "/".join(current_parts),
                    "folders": {},
                    "files": [],
                }
            node = folders[part]

        node["files"].append(
            {
                "name": item.get("name") or parts[-1],
                "path": rel,
                "size": item.get("size"),
                "mtime": item.get("mtime"),
            }
        )

    def _to_list(node: Dict[str, Any]) -> Dict[str, Any]:
        folder_values = list(node["folders"].values())
        folder_values.sort(key=lambda x: x["name"])
        files = list(node["files"])
        files.sort(key=lambda x: x["path"])
        return {
            "name": node["name"],
            "path": node["path"],
            "folders": [_to_list(child) for child in folder_values],
            "files": files,
        }

    return _to_list(root)


def attach_empty_folders(tree: Dict[str, Any], folder_paths: List[str]) -> Dict[str, Any]:
    """把"磁盘上存在、但一个宏都没有"的文件夹补进已经建好的树里。

    背景：`build_macro_tree` 只用**宏文件**路径反推目录结构，所以空文件夹
    （新建后还没放宏）根本不会出现在树里 —— 用户建完就找不到它，也就没法
    把它选中当粘贴/移动目标。这里按目录实际路径把这些节点补上，前端再给
    展开后的空文件夹渲染一行"（空）"提示。

    ⚠️ 刻意不改 `build_macro_tree` 本身：`tools/verify_parser_split.py` 会拿它
    和拆分前的老实现做 AST 逐字节比对，动它就等于打破那条拆分母版校验。
    """
    for raw in folder_paths or []:
        rel = str(raw or "").strip().replace("\\", "/").strip("/")
        parts = [part for part in rel.split("/") if part]
        if not parts:
            continue
        node = tree
        current_parts: List[str] = []
        for part in parts:
            current_parts.append(part)
            folders = node.setdefault("folders", [])
            child = next((item for item in folders if item.get("name") == part), None)
            if child is None:
                child = {
                    "name": part,
                    "path": "/".join(current_parts),
                    "folders": [],
                    "files": [],
                }
                folders.append(child)
            node = child
    _sort_children(tree)
    return tree


def _sort_children(node: Dict[str, Any]) -> None:
    folders = node.get("folders") or []
    folders.sort(key=lambda item: str(item.get("name", "")))
    for child in folders:
        _sort_children(child)
