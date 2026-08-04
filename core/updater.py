"""自动更新模块

对应设计文档"更新模块(Updater)":
  - 检查最新版本(默认 GitHub Releases),提示或下载更新。
  - 使用 HTTPS 获取版本信息,校验返回内容。

为纯逻辑 + requests;非 Windows/无网络时仅做版本号比较。
默认仓库占位 CLEANER_REPO,使用方可配置。
"""

import json
from dataclasses import dataclass
from typing import Optional

try:
    import requests
except Exception:  # pragma: no cover
    requests = None

# 使用示例仓库占位,实际使用请替换为项目真实 Releases 地址
DEFAULT_API = "https://api.github.com/repos/YZ0322/CleanerPro/releases/latest"
CURRENT_VERSION = "1.0.0"


@dataclass
class UpdateInfo:
    has_update: bool
    latest_version: str = ""
    download_url: str = ""
    notes: str = ""


class Updater:
    def __init__(self, current_version: str = CURRENT_VERSION,
                 api_url: str = DEFAULT_API, timeout: int = 10):
        self.current_version = current_version
        self.api_url = api_url
        self.timeout = timeout

    @staticmethod
    def _parse_version(v: str) -> tuple[int, ...]:
        nums: list[int] = []
        for part in v.lstrip("vV").split("."):
            try:
                nums.append(int(part))
            except ValueError:
                nums.append(0)
        return tuple(nums)

    def compare(self, latest: str) -> bool:
        return self._parse_version(latest) > self._parse_version(self.current_version)

    def check(self) -> UpdateInfo:
        """请求远程版本信息。失败/无网络返回 has_update=False。"""
        if requests is None:
            return UpdateInfo(has_update=False)
        try:
            resp = requests.get(self.api_url, timeout=self.timeout)
            if resp.status_code != 200:
                return UpdateInfo(has_update=False)
            data = resp.json()
            latest = str(data.get("tag_name", "")).lstrip("vV")
            info = UpdateInfo(
                has_update=self.compare(latest),
                latest_version=latest,
                download_url=data.get("html_url", ""),
                notes=data.get("body", ""),
            )
            return info
        except Exception:
            return UpdateInfo(has_update=False)

    def download(self, url: str, dest: str) -> bool:
        """下载更新包到 dest。返回是否成功。"""
        if requests is None:
            return False
        try:
            resp = requests.get(url, timeout=self.timeout * 6, stream=True)
            if resp.status_code != 200:
                return False
            with open(dest, "wb") as fh:
                for chunk in resp.iter_content(8192):
                    fh.write(chunk)
            return True
        except Exception:
            return False
