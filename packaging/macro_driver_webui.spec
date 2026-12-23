# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 打包配置：onEDir 形式，输出「宏驱动控制台」文件夹
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

root = Path(SPECPATH).resolve().parent

datas = [
    (str(root / 'webui'), 'webui'),
    (str(root / 'docs'), 'docs'),
    (str(root / '宏执行框架3.2.py'), '.'),
    (str(root / '防跳秒精简版.py'), '.'),
    (str(root / 'Interception'), 'Interception'),
]
binaries = [
    (str(root / '_standby_engine.cp313-win_amd64.pyd'), '.'),
]
hiddenimports = [
    'webview.platforms.winforms',
    'webview.platforms.edgechromium',
    'clr',
    'pynput.keyboard._win32',
    'pynput.mouse._win32',
    '_standby_engine',
]
for pkg in ('webview', 'rapidocr_onnxruntime'):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

# 动态加载 / 插件 / 旧执行框架所需的项目包与标准库子模块
for pkg in ('macro_engine', 'recorder', 'engine', 'macro_io', 'automation', 'bridge', 'core'):
    hiddenimports += collect_submodules(pkg)
hiddenimports += collect_submodules('email')
hiddenimports += ['smtplib', 'lenient_json', 'dxgi_capture', 'psutil', 'pynput']

a = Analysis(
    [str(root / 'webui_app.py')],
    pathex=[str(root)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['matplotlib', 'pandas', 'scipy', 'PyQt5', 'PySide6', 'IPython', 'pytest', 'notebook'],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='宏驱动控制台',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='宏驱动控制台',
)
