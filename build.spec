# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 打包配置(单目录 / onedir,数据放 exe 同级,便携)
# 使用: pyinstaller build.spec
# 产物: dist/CleanerPro/CleanerPro.exe + _internal/ + config/ (logs/backups 首次运行自动创建)
# 说明: 管理员权限通过 manifest(uac_admin)请求,无需 main.py 内再 ShellExecute 提权。

import os

block_cipher = None

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    # 仅把"只读默认配置"打进 exe 内部(_MEIPASS);logs/backups 运行时在 exe 同级创建。
    datas=[
        ("config/junk_rules.json", "config"),
        ("config/exclude_default.json", "config"),
        ("config/settings.json", "config"),
    ],
    hiddenimports=[
        "PyQt5", "PyQt5.QtWidgets", "PyQt5.QtCore", "PyQt5.QtGui",
        "win32api", "win32con", "win32security", "win32file",
        "win32gui", "win32process", "pywintypes", "win32com",
        "send2trash", "send2trash.exceptions", "psutil", "requests",
        "core", "core.app_paths", "ui",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=["build_runtime_hook.py"],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="CleanerPro",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,          # 无控制台窗口(纯 GUI)
    icon=None,
    uac_admin=True,         # 请求管理员权限(manifest)
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="CleanerPro",
)
