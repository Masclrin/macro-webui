# -*- coding: utf-8 -*-
"""自动化脚本 / 宏 / 模板的列表、读写与文件选择、进程列表。"""

import json
import os
from core.paths import BASE_DIR, MACRO_ROOT
from .common import _ok, _err


class AssetsApiMixin:
    def list_auto_scripts(self):
        try:
            scripts = []
            script_dir = str(BASE_DIR / "自动化脚本")
            if os.path.exists(script_dir):
                for f in os.listdir(script_dir):
                    if f.endswith(".auto.json"):
                        path = os.path.join(script_dir, f)
                        scripts.append({
                            "name": f,
                            "path": path,
                            "modified": os.path.getmtime(path),
                        })
            return _ok(scripts)
        except Exception as e:
            return _err(f"列出脚本失败: {e}")

    def load_auto_script(self, path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return _ok(data)
        except Exception as e:
            return _err(f"加载脚本失败: {e}")

    def save_auto_script(self, path, graph_json):
        try:
            if isinstance(graph_json, str):
                data = json.loads(graph_json)
            else:
                data = graph_json
            script_dir = os.path.dirname(path)
            if script_dir and not os.path.exists(script_dir):
                os.makedirs(script_dir, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            return _ok()
        except Exception as e:
            return _err(f"保存脚本失败: {e}")

    def list_macros(self):
        try:
            macros = []
            macro_dir = str(MACRO_ROOT)
            if os.path.exists(macro_dir):
                for root, dirs, files in os.walk(macro_dir):
                    for f in files:
                        if f.endswith(".json"):
                            path = os.path.join(root, f)
                            macros.append({
                                "name": f,
                                "path": path,
                            })
            return _ok(macros)
        except Exception as e:
            return _err(f"列出宏文件失败: {e}")

    def list_templates(self):
        try:
            templates = []
            tpl_dir = str(BASE_DIR / "图片模板")
            if not os.path.exists(tpl_dir):
                os.makedirs(tpl_dir, exist_ok=True)
            for root, dirs, files in os.walk(tpl_dir):
                for f in files:
                    if f.lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".tiff")):
                        path = os.path.join(root, f)
                        templates.append({
                            "name": f,
                            "path": path,
                        })
            return _ok(templates)
        except Exception as e:
            return _err(f"列出模板图片失败: {e}")

    def choose_program_file(self):
        try:
            from webview import FileDialog
            if self._window is None:
                return _err("窗口未就绪")
            result = self._window.create_file_dialog(
                FileDialog.OPEN,
                allow_multiple=False,
                file_types=("可执行文件 (*.exe;*.bat;*.cmd;*.lnk;*.ps1)", "所有文件 (*.*)"),
            )
            if not result:
                return _ok(canceled=True)
            return _ok(data={"path": str(result[0])})
        except Exception as e:
            return _err(f"选择程序文件失败: {e}")

    def choose_script_file(self):
        try:
            from webview import FileDialog
            if self._window is None:
                return _err("窗口未就绪")
            script_dir = str(BASE_DIR / "自动化脚本")
            if not os.path.exists(script_dir):
                os.makedirs(script_dir, exist_ok=True)
            result = self._window.create_file_dialog(
                FileDialog.OPEN,
                allow_multiple=False,
                directory=script_dir,
                file_types=("自动化脚本 (*.auto.json;*.json)", "所有文件 (*.*)"),
            )
            if not result:
                return _ok(canceled=True)
            return _ok(data={"path": str(result[0])})
        except Exception as e:
            return _err(f"选择脚本文件失败: {e}")

    def choose_folder(self, initial_dir=None):
        try:
            from webview import FileDialog
            if self._window is None:
                return _err("窗口未就绪")
            if not initial_dir:
                initial_dir = str(BASE_DIR / "数字匹配模板")
            if not os.path.exists(initial_dir):
                os.makedirs(initial_dir, exist_ok=True)
            result = self._window.create_file_dialog(
                FileDialog.FOLDER,
                directory=initial_dir,
            )
            if not result:
                return _ok(canceled=True)
            return _ok(data={"path": str(result[0])})
        except Exception as e:
            return _err(f"选择文件夹失败: {e}")

    def get_process_list(self):
        try:
            import subprocess
            result = subprocess.run(
                ["tasklist", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, timeout=5,
            )
            processes = []
            seen = set()
            for line in result.stdout.strip().split("\n"):
                parts = line.strip().strip('"').split('","')
                if len(parts) >= 2:
                    name = parts[0].strip('"')
                    pid = parts[1].strip('"')
                    key = name.lower()
                    if key not in seen:
                        seen.add(key)
                        processes.append({"name": name, "pid": pid})
            processes.sort(key=lambda p: p["name"].lower())
            return _ok(processes)
        except Exception as e:
            return _err(f"获取进程列表失败: {e}")
