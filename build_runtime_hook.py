"""PyInstaller 运行时钩子(打包后生效;源码运行不执行)。

职责: 打包成 onedir 后,只读默认配置(config/*.json)被打进 _MEIPASS。
但运行时所有目录都定位到 exe 同级(BASE_DIR)。本钩子在程序启动最早期,
把 _MEIPASS/config 下的默认文件"补齐"到 exe 同级 config/(仅当用户尚未
生成自定义文件时),保证 junk_rules.json / exclude_default.json 一定存在。
"""

import os
import sys


def _bootstrap():
    if not getattr(sys, "frozen", False):
        return  # 源码运行: 直接用仓库内 config/,无需处理
    base = getattr(sys, "_MEIPASS", None)
    if not base:
        return
    cfg_src = os.path.join(base, "config")
    if not os.path.isdir(cfg_src):
        return
    exe_dir = os.path.dirname(sys.executable)
    cfg_dst = os.path.join(exe_dir, "config")
    os.makedirs(cfg_dst, exist_ok=True)
    for name in ("junk_rules.json", "exclude_default.json", "settings.json"):
        src = os.path.join(cfg_src, name)
        dst = os.path.join(cfg_dst, name)
        if os.path.isfile(src) and not os.path.exists(dst):
            try:
                with open(src, "rb") as fh:
                    data = fh.read()
                with open(dst, "wb") as fh:
                    fh.write(data)
            except OSError:
                pass


_bootstrap()
