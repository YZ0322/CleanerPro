"""微信/QQ 缓存专项清理模块

对应设计文档"微信/QQ深度清理(可选增强)":
  - 定位 Windows 版微信/QQ 的缓存目录(图片、语音、视频、文件等)。
  - 返回待清理目录列表及其大小,供用户预览确认。

路径基于 %USERPROFILE%/Documents/WeChat Files 与 AppData 下的 QQ/TIM。
"""

import os
from dataclasses import dataclass, field
from typing import List, Optional

WECHAT_BASE = os.path.join(os.path.expandvars("%USERPROFILE%"),
                           "Documents", "WeChat Files")
QQ_APP_PATH_FRAGMENTS = [
    os.path.join(os.path.expandvars("%APPDATA%"), "Tencent", "QQ"),
    os.path.join(os.path.expandvars("%APPDATA%"), "Tencent", "Tim"),
]

# 微信缓存子目录关键字
WECHAT_CACHE_DIRS = [
    "FileStorage\\Cache",
    "FileStorage\\Video",
    "FileStorage\\Image",
    "FileStorage\\Voice",
    "FileStorage\\File",
]


@dataclass
class AppCacheItem:
    app: str
    path: str
    size: int


@dataclass
class AppCacheResult:
    items: List[AppCacheItem] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


class AppDataCleaner:
    def scan(self, on_progress: Optional[callable] = None) -> AppCacheResult:
        result = AppCacheResult()
        self._scan_wechat(result)
        self._scan_qq(result)
        return result

    def _dir_size(self, path: str) -> int:
        total = 0
        for root, _d, files in os.walk(path):
            for f in files:
                fp = os.path.join(root, f)
                try:
                    total += os.path.getsize(fp)
                except OSError:
                    continue
        return total

    def _scan_wechat(self, result: AppCacheResult) -> None:
        if not os.path.isdir(WECHAT_BASE):
            return
        for entry in os.scandir(WECHAT_BASE):
            if not entry.is_dir():
                continue
            for frag in WECHAT_CACHE_DIRS:
                target = os.path.join(entry.path, frag)
                if os.path.isdir(target):
                    result.items.append(AppCacheItem(
                        app="WeChat", path=target, size=self._dir_size(target)))

    def _scan_qq(self, result: AppCacheResult) -> None:
        for base in QQ_APP_PATH_FRAGMENTS:
            if not os.path.isdir(base):
                continue
            for root, dirs, _f in os.walk(base):
                for d in dirs:
                    low = d.lower()
                    if low in ("image", "video", "file", "voice", "cache"):
                        target = os.path.join(root, d)
                        result.items.append(AppCacheItem(
                            app="QQ", path=target, size=self._dir_size(target)))
