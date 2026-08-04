"""应用配置持久化(config/settings.json)。

提供 ConfigStore:
  - 持久化:模拟模式、自动更新、排除规则、白名单、UI 偏好等;
  - 读写单文件 JSON,默认值友好,版本字段支持未来迁移;
  - 跨进程安全(简单的原子写:写临时文件 + os.replace);
  - 不依赖外部库,纯标准库。

约定:任何 UI / 业务模块需要的"用户可调配置"都走本模块,避免散落 cfg 文件。
"""

import json
import os
import threading
import time
from typing import Any, Dict, List

from core.app_paths import CONFIG_DIR

DEFAULT_CONFIG_DIR = CONFIG_DIR

DEFAULTS: Dict[str, Any] = {
    "version": 1,
    "simulate": False,           # 真实删除 vs 模拟
    "auto_update": False,        # 启动时自动检查更新
    "max_workers": 0,            # 并行删除线程数,0=自动
    "permanent": False,          # True=物理删除,False=失败回退回收站
    "protect_windows": True,     # 内置 Windows 关键路径保护
    "log_retention_days": 30,    # 日志保留天数
    # 白名单:glob 模式,匹配的文件/目录跳过清理
    "exclude_rules": [
        "C:\\Windows\\**",
        "C:\\Program Files\\**",
        "C:\\Program Files (x86)\\**",
    ],
}


class ConfigStore:
    """应用全局配置持久化。线程安全,简单可靠。"""

    def __init__(self, config_dir: str = DEFAULT_CONFIG_DIR,
                 filename: str = "settings.json"):
        self.path = os.path.join(config_dir, filename)
        self._lock = threading.Lock()
        self._data: Dict[str, Any] = dict(DEFAULTS)
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self.path):
            self._save()
            return
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            # 合并默认值,保证新增字段也能用
            merged = dict(DEFAULTS)
            if isinstance(data, dict):
                merged.update(data)
            self._data = merged
        except (OSError, json.JSONDecodeError):
            # 配置文件损坏 → 保留内存默认值,稍后写入恢复
            self._data = dict(DEFAULTS)
            self._save()

    def _save(self) -> None:
        """原子写:写 .tmp 后 os.replace,避免崩溃中途导致损坏。"""
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = f"{self.path}.{os.getpid()}.{int(time.time() * 1000)}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except OSError:
            # 写入失败不致命(可能是只读环境)
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = value
        self._save()

    def all(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._data)

    # ---------- 白名单增删 ----------
    def add_exclude(self, pattern: str) -> bool:
        """添加一条排除规则(glob)。返回是否新增成功(已存在则 False)。"""
        pattern = (pattern or "").strip()
        if not pattern:
            return False
        with self._lock:
            rules: List[str] = list(self._data.get("exclude_rules", []))
            if pattern in rules:
                return False
            rules.append(pattern)
            self._data["exclude_rules"] = rules
        self._save()
        return True

    def remove_exclude(self, pattern: str) -> bool:
        with self._lock:
            rules: List[str] = list(self._data.get("exclude_rules", []))
            if pattern not in rules:
                return False
            rules.remove(pattern)
            self._data["exclude_rules"] = rules
        self._save()
        return True

    def update_exclude_rules(self, rules: List[str]) -> None:
        """整体替换白名单(用于编辑后保存)。"""
        with self._lock:
            self._data["exclude_rules"] = list(rules or [])
        self._save()
