# -*- coding: utf-8 -*-
"""
一键打包脚本（Windows）：生成可分发的「宏驱动控制台」文件夹与 zip。

用法（在仓库根目录执行）：
    python packaging/build_exe.py
依赖：pip install pyinstaller （建议在已安装 bin/requirements.txt 的环境中执行）
"""
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD_DIR = ROOT / 'build_pyinstaller'
DIST_DIR = ROOT / 'dist'
APP_NAME = '宏驱动控制台'
VERSION = '3.3.0'


def run(cmd):
    print('>', ' '.join(map(str, cmd)))
    subprocess.check_call(cmd)


def main():
    spec = ROOT / 'packaging' / 'macro_driver_webui.spec'
    run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean',
         '--distpath', str(DIST_DIR), '--workpath', str(BUILD_DIR), str(spec)])
    app_dir = DIST_DIR / APP_NAME
    if not app_dir.exists():
        sys.exit(f'未生成输出目录: {app_dir}')

    # 1) 运行期放在 exe 同级的用户数据/外部目录
    (app_dir / '宏').mkdir(exist_ok=True)
    examples_src = ROOT / 'examples' / 'macros'
    if examples_src.exists():
        shutil.copytree(examples_src, app_dir / '宏' / '示例', dirs_exist_ok=True)
    (app_dir / '自动化脚本').mkdir(exist_ok=True)
    (app_dir / '图片模板').mkdir(exist_ok=True)

    # 2) 插件目录（运行时从 exe 同级 plugins/ 加载）
    shutil.copytree(ROOT / 'plugins', app_dir / 'plugins', dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))

    # 3) 驱动安装器与急救脚本
    ins_src = ROOT / 'Interception'
    shutil.copytree(ins_src, app_dir / 'Interception', dirs_exist_ok=True)
    bin_dir = app_dir / 'bin'
    bin_dir.mkdir(exist_ok=True)
    for name in ('安装驱动_管理员运行_l.bat', '卸载Interception驱动.bat',
                 '重置Interception驱动.bat', '键盘急救修复.py', '诊断.bat'):
        src = ROOT / 'bin' / name
        if src.exists():
            shutil.copy2(src, bin_dir / name)

    # 4) 顶层便捷入口 + 说明
    (app_dir / '安装驱动_管理员运行.bat').write_text(
        '@echo off\r\ncd /d "%~dp0bin"\r\ncall "安装驱动_管理员运行_l.bat"\r\n',
        encoding='utf-8')
    (app_dir / '键盘急救修复.bat').write_text(
        '@echo off\r\ncd /d "%~dp0"\r\npython "bin\\键盘急救修复.py"\r\npause\r\n',
        encoding='utf-8')
    for doc in ('README.md', 'LICENSE', 'THIRD_PARTY_NOTICES.md'):
        src = ROOT / doc
        if src.exists():
            shutil.copy2(src, app_dir / doc)
    # 默认亮色主题，和视频教程保持一致
    (app_dir / 'webui_param_config.json').write_text(
        '{\n    "webui": {\n        "UI_THEME": "light"\n    }\n}\n', encoding='utf-8')

    # 5) 清理 __pycache__
    for p in app_dir.rglob('__pycache__'):
        shutil.rmtree(p, ignore_errors=True)

    # 6) 打 zip
    zip_path = DIST_DIR / f'MacroDriver-WebUI-v{VERSION}-win64.zip'
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in app_dir.rglob('*'):
            if p.is_file():
                zf.write(p, Path(APP_NAME) / p.relative_to(app_dir))
    size_mb = zip_path.stat().st_size / 1024 / 1024
    print(f'\n打包完成: {zip_path} ({size_mb:.1f} MB)')


if __name__ == '__main__':
    main()
