"""Windows C盘清理软件 - 程序入口

职责:
1. 检测当前进程是否拥有管理员权限。
2. 若未提权且运行于 Windows,则通过 ShellExecute "runas" 触发 UAC
   提示并以管理员身份重启自身(借鉴设计文档示例)。
3. 在管理员权限下启动 PyQt5 主窗口。

注意:本文件保持尽量精简,仅做提权与启动,复杂逻辑置于 core/ 与 ui/。
"""

import os
import sys

IS_WINDOWS = sys.platform == "win32"


def is_admin() -> bool:
    """返回当前进程是否为管理员。非 Windows 平台直接返回 True。"""
    if not IS_WINDOWS:
        return True
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin() -> None:
    """以管理员权限(runas)重启当前进程,触发 UAC 提示。"""
    try:
        import ctypes
        python_exe = sys.executable
        script = os.path.abspath(sys.argv[0])
        params = " ".join(f'"{arg}"' for arg in sys.argv[1:])
        # 0x00000001 = SW_SHOWNORMAL
        ctypes.windll.shell32.ShellExecuteW(
            None, "runas", python_exe, f'"{script}" {params}', None, 1
        )
    except Exception as exc:  # pragma: no cover - 依赖真实 UAC 环境
        print(f"无法请求管理员权限: {exc}", file=sys.stderr)


def main() -> None:
    if IS_WINDOWS and not is_admin():
        print("[UAC] 当前非管理员权限,请求提权重启...")
        relaunch_as_admin()
        sys.exit(0)

    from PyQt5.QtWidgets import QApplication
    from ui.main_window import MainWindow
    from ui.theme import apply_theme
    from core.app_paths import ensure_dirs

    # 源码与打包两种形态下,确保可写目录(logs/backups)存在
    ensure_dirs()

    app = QApplication(sys.argv)
    app.setApplicationName("CleanerPro - Windows 清理工具")
    app.setStyle("Fusion")
    apply_theme(app)

    window = MainWindow()
    window.show()

    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
