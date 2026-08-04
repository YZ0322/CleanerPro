"""统一的数据 / 资源目录定位。

为什么要这个模块:
  - 源码运行:仓库根目录(含 config/ logs/ backups/)与 core/ 同级;
  - PyInstaller onedir 打包:exe 位于 dist/CleanerPro/CleanerPro.exe,
    config/ logs/ backups/ 通过 build.spec 的 datas 放在 exe **同级**,
    而 core/*.py 实际在 dist/CleanerPro/_internal/core/,旧的
    dirname(dirname(__file__)) 会指向 _internal,找不到数据目录。

策略(便携,数据放 exe 同级):
  - BASE_DIR = 打包时(sys._MEIPASS 存在)用 exe 同级目录;
              源码时用仓库根(本文件在 core/ 下,往上两级)。
  - CONFIG_DIR / LOGS_DIR / BACKUPS_DIR 均为 BASE_DIR 下子目录,
    __init__ 时按需创建可写目录。
"""

import os
import sys

if getattr(sys, "frozen", False):
    # 打包后:exe 所在目录(onedir -> dist/CleanerPro/)
    BASE_DIR = os.path.dirname(sys.executable)
else:  # 源码运行
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CONFIG_DIR = os.path.join(BASE_DIR, "config")
LOGS_DIR = os.path.join(BASE_DIR, "logs")
BACKUPS_DIR = os.path.join(BASE_DIR, "backups")


def ensure_dirs() -> None:
    """确保可写目录存在(配置目录通常由 spec 提供默认文件,不强制建空目录)。"""
    os.makedirs(LOGS_DIR, exist_ok=True)
    os.makedirs(BACKUPS_DIR, exist_ok=True)
