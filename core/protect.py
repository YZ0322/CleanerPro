"""保护规则模块

提供文件路径的匹配判断,用于区分"受保护/可清理"文件。
规则来源:
  - 默认保护白名单(config/exclude_default.json 的 protect_paths / protect_name_globs)
  - 用户排除规则(config/exclude_default.json 的 user_excludes)

设计要点(对应设计文档"安全与权限管控"):
  - 预置 Windows 系统关键目录/文件保护,任何匹配项跳过清理。
  - 用户可在设置中追加额外排除规则(路径前缀 / 文件名通配 / 扩展名)。
  - 所有匹配均大小写不敏感,适配 Windows 文件系统。
"""

import fnmatch
import json
import os
import re
from typing import Dict, List, Optional

from core.app_paths import CONFIG_DIR

DEFAULT_CONFIG_PATH = os.path.join(CONFIG_DIR, "exclude_default.json")


def _glob_to_regex(pattern: str) -> re.Pattern:
    """将 fnmatch/glob 模式翻译为正则,跨平台大小写不敏感。

    支持 * ? [...] 与 **,后者匹配任意层目录(含 0 层)。
    """
    p = pattern.strip()
    # 路径分隔符:Windows 上 \ 与 / 等价
    p = p.replace("\\", "/")
    out = []
    i = 0
    while i < len(p):
        c = p[i]
        if c == "*":
            if i + 1 < len(p) and p[i + 1] == "*":
                # ** : 任意层目录(零或多层)。
                # 这里用 .* 并开启 DOTALL 让 . 匹配换行(但 fnmatch 用 '/' 也匹配)
                # Windows 路径里 / 就是路径分隔,语义上 ** 应"匹配任意字符含 /"。
                # 因此直接用 .*;开启 DOTALL 防止意外多行。
                out.append(".*")
                i += 2
                # 吃掉后随的 /(避免 C:\\**\\ 这种重复分隔)
                if i < len(p) and p[i] == "/":
                    i += 1
                continue
            # 单 * : 匹配除 / 外的任意字符
            out.append("[^/]*")
            i += 1
            continue
        if c == "?":
            out.append("[^/]")
            i += 1
            continue
        if c == "/":
            out.append(r"/")
            i += 1
            continue
        if c in r".^$+()[]{}|":
            out.append("\\" + c)
            i += 1
            continue
        out.append(c)
        i += 1
    return re.compile("^" + "".join(out) + "$",
                      re.IGNORECASE | re.DOTALL)


class ProtectRules:
    """保护规则集合,负责判定路径是否应被排除/保护。

    两类来源:
      1) config/exclude_default.json:预置 protect_paths / protect_name_globs(只读);
      2) user_excludes / 运行时 add_user_exclude:用户配置(支持 glob 与扩展名)。
      3) glob_excludes:fnmatch/glob 模式列表(支持 **),与 ConfigStore 互通。
    """

    def __init__(self, config_path: str = DEFAULT_CONFIG_PATH):
        self.protect_paths: List[str] = []
        self.protect_name_globs: List[str] = []
        self.user_path_prefixes: List[str] = []
        self.user_name_globs: List[str] = []
        self.user_exts: List[str] = []
        self.glob_excludes: List[str] = []   # 来自 ConfigStore 的 glob 规则
        self._glob_cache: List[re.Pattern] = []
        self.load(config_path)

    def load(self, config_path: str) -> None:
        try:
            with open(config_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, json.JSONDecodeError):
            data = {}
        self.protect_paths = [p.lower() for p in data.get("protect_paths", [])]
        self.protect_name_globs = [g.lower() for g in data.get("protect_name_globs", [])]
        user = data.get("user_excludes", {})
        self.user_path_prefixes = [p.lower() for p in user.get("path_prefixes", [])]
        self.user_name_globs = [g.lower() for g in user.get("name_globs", [])]
        self.user_exts = [e.lower() for e in user.get("exts", [])]

    def set_glob_excludes(self, patterns: List[str]) -> None:
        """从 ConfigStore 注入 glob 规则(运行时热更新,无需重新 load JSON)。"""
        self.glob_excludes = list(patterns or [])
        self._glob_cache = [_glob_to_regex(p) for p in self.glob_excludes]

    def is_protected(self, path: str) -> bool:
        """返回 True 表示该路径受保护,不应被清理。"""
        low = path.lower()
        # 统一把 \ 替换为 /,确保 glob 模式与 Windows 路径匹配
        low_for_glob = low.replace("\\", "/")
        for prefix in self.protect_paths:
            if prefix in low:
                return True
        for prefix in self.user_path_prefixes:
            if low.startswith(prefix):
                return True
        name = os.path.basename(path).lower()
        ext = os.path.splitext(name)[1]
        for glob in self.protect_name_globs:
            if fnmatch.fnmatch(name, glob):
                return True
        for glob in self.user_name_globs:
            if fnmatch.fnmatch(name, glob):
                return True
        if ext in self.user_exts:
            return True
        # glob 规则(支持路径或纯文件名)
        for rgx in self._glob_cache:
            if rgx.match(low_for_glob) or rgx.match(name):
                return True
        return False

    def add_user_exclude(self, path_prefix: str = "", name_glob: str = "", ext: str = "") -> None:
        if path_prefix:
            self.user_path_prefixes.append(path_prefix.lower())
        if name_glob:
            self.user_name_globs.append(name_glob.lower())
        if ext:
            self.user_exts.append(ext.lower())
