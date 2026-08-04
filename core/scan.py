"""扫描模块

对应设计文档"扫描模块(Scan)":
  - 按用户选择的盘符/目录,递归扫描临时文件、系统缓存、日志、
    Windows 更新残留、浏览器缓存、回收站等。
  - 输出:扫描结果列表(路径、大小、类型、修改时间)与可释放空间估算。
  - 错误处理:跳过无权限文件夹(记录),遇到 IO 错误继续。
  - 性能:线程池(ThreadPoolExecutor)并行遍历各子目录 + 单线程安全汇总;
    实时进度回调;可取消。

分类依据 config/junk_rules.json。

为便于 UI 集成,扫描类使用回调(on_progress / on_item)上报,
不依赖 PyQt;UI 层用 QThread 包装并转信号。
"""

import json
import os
import queue
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from core.app_paths import CONFIG_DIR

DEFAULT_RULES_PATH = os.path.join(CONFIG_DIR, "junk_rules.json")

# 线程池默认大小:磁盘 IO 密集型,线程在等待 IO 时释放 GIL,可近似线性并发。
# 扫描单盘时 IO 绝大多数时间花在等待磁盘,更多线程能更好地饱和队列。
# 取 CPU 核数的 8 倍,并放宽上限到 64(SSD 上可显著更快,机械盘也不易崩)。
_DEFAULT_MAX_WORKERS = min(64, (os.cpu_count() or 4) * 8)

# 每扫描 N 个目录才回传一批命中给 GUI,避免海量信号卡死界面。
_BATCH_DIRS = 64

# 扫描时整体跳过的巨型/无意义系统目录(小写化前缀),显著减少无效遍历,
# 既加速又避免大量 PermissionError 噪音。这些是 Windows 维护用目录,
# 其垃圾由专门规则(如 system_cache/prefetch)以更精确的方式命中。
#
# ⚠️ 注意:跳过项必须与 junk_rules.json 的规则"不冲突"。例如 windows_update
# 规则要扫 \windows\winsxs\temp\,因此这里不能整体跳过 \windows\winsxs,
# 而只跳过 winsxs 下非 temp 的维护子目录(manifest/backup/filemaps/...),
# 以免漏扫真正的垃圾。
_SKIP_DIR_PREFIXES = (
    r"\system volume information",
    r"$recycle.bin",
    r"\windows\servicing",
    r"\windows\softwarerepository",
    r"\programdata\microsoft\windows\wer",
    r"\windows\assembly",
    r"\users\all users",
    r"\programdata\package cache",
)
# winsxs 下仅跳过非 temp 的维护子目录(保留 \windows\winsxs\temp 供 windowsupdate 规则命中)
# 注意 x86/amd64/wow64 目录名带点号(如 x86_microsoft.windows...),前缀需带点匹配。
_SKIP_WINXS_SUBDIRS = (
    r"\windows\winsxs\manifest",
    r"\windows\winsxs\backup",
    r"\windows\winsxs\filemaps",
    r"\windows\winsxs\installtemp",
    r"\windows\winsxs\x86_microsoft.",
    r"\windows\winsxs\amd64_microsoft.",
    r"\windows\winsxs\wow64_microsoft.",
)


# GUI 单次批量回传的命中项数量上限(避免海量信号)。
_BATCH_ITEMS = 500


def _is_skipped_dir(low_path: str) -> bool:
    for pre in _SKIP_DIR_PREFIXES:
        if low_path.endswith(pre) or (pre + "\\") in low_path:
            return True
    # winsxs:仅跳过白名单内的维护子目录,保留 \windows\winsxs\temp 等垃圾目录
    if r"\windows\winsxs" in low_path:
        for sub in _SKIP_WINXS_SUBDIRS:
            if sub in low_path:   # 子目录前缀包含即可(x86_microsoft. 后跟 windows...)
                return True
        return False  # winsxs 下其它子目录(含 temp)正常扫描
    return False


@dataclass
class ScanItem:
    path: str
    size: int
    category: str
    category_label: str
    mtime: float = 0.0


@dataclass
class ScanResult:
    items: List[ScanItem] = field(default_factory=list)
    total_size: int = 0
    errors: List[str] = field(default_factory=list)
    scanned_dirs: int = 0
    cancelled: bool = False
    by_category: Dict[str, List[ScanItem]] = field(default_factory=dict)

    def add(self, item: ScanItem) -> None:
        self.items.append(item)
        self.total_size += item.size
        self.by_category.setdefault(item.category, []).append(item)

    @property
    def category_counts(self) -> Dict[str, int]:
        """每个分类的项数。"""
        return {k: len(v) for k, v in self.by_category.items()}

    @property
    def category_sizes(self) -> Dict[str, int]:
        """每个分类的累计大小。"""
        return {k: sum(it.size for it in v) for k, v in self.by_category.items()}


@dataclass
class _RuleIndex:
    """预编译分类规则,提供 O(1) 扩展名 / 路径片段快查。"""
    ext_map: Dict[str, str] = field(default_factory=dict)        # ext(小写) -> category
    name_map: Dict[str, str] = field(default_factory=dict)        # name(小写) -> category
    path_frags: List[Tuple[str, str]] = field(default_factory=list)  # (frag小写, category)
    name_globs: List[Tuple[str, str]] = field(default_factory=list)  # (glob小写, category)


class Scanner:
    """递归扫描磁盘,按规则分类垃圾文件(多线程并行遍历)。

    性能优化要点:
      - 规则预编译为扩展名/文件名/路径片段索引,分类匹配从 O(规则数) 降到接近 O(1)。
      - 命中项在扫描线程内聚合,按固定数量批量回传 GUI,杜绝逐文件跨线程信号。
    """

    def __init__(self, rules_path: str = DEFAULT_RULES_PATH,
                 max_workers: int = _DEFAULT_MAX_WORKERS):
        self.rules = self._load_rules(rules_path)
        self.max_workers = max_workers
        self._cancel_event = threading.Event()
        self._index = self._build_index(self.rules)

    @staticmethod
    def _load_rules(rules_path: str) -> Dict:
        try:
            with open(rules_path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, json.JSONDecodeError):
            return {"categories": {}}

    @staticmethod
    def _build_index(rules: Dict) -> _RuleIndex:
        """预编译分类规则,建立扩展名/文件名/路径片段索引。"""
        import fnmatch
        idx = _RuleIndex()
        for key, rule in rules.get("categories", {}).items():
            for e in rule.get("exts", []):
                idx.ext_map["." + e.lower().lstrip(".")] = key
            for g in rule.get("name_globs", []):
                gl = g.lower()
                # 纯文件名(无通配符)直接建精确映射;含通配符入 globs 列表
                if "*" not in gl and "?" not in gl:
                    idx.name_map[gl] = key
                else:
                    idx.name_globs.append((gl, key))
            for frag in rule.get("path_globs", []):
                idx.path_frags.append((frag.lower(), key))
        idx._fnmatch = fnmatch.fnmatch  # 复用模块级 fnmatch
        return idx

    def cancel(self) -> None:
        self._cancel_event.set()

    def reset(self) -> None:
        self._cancel_event.clear()

    def classify(self, low_path: str, nlow: str, low_ext: str) -> Optional[str]:
        """返回匹配的分类 key;无匹配返回 None。

        入参需为已小写化字符串,避免重复 lower() 调用。
        匹配优先级:扩展名 -> 精确文件名 -> 路径片段 -> 通配文件名。
        """
        if low_ext in self._index.ext_map:
            return self._index.ext_map[low_ext]
        if nlow in self._index.name_map:
            return self._index.name_map[nlow]
        for frag, key in self._index.path_frags:
            if frag in low_path:
                return key
        if self._index.name_globs:
            for glob, key in self._index.name_globs:
                if self._index._fnmatch(nlow, glob):
                    return key
        return None

    def scan(self, drives: List[str],
             enabled_categories: Optional[Dict[str, bool]] = None,
             on_progress: Optional[Callable[[str, int], None]] = None,
             on_item: Optional[Callable[[ScanItem], None]] = None,
             on_items: Optional[Callable[[List[ScanItem]], None]] = None,
             max_depth: int = 40) -> ScanResult:
        """扫描多个盘符/目录,返回 ScanResult。

        enabled_categories: {category_key: bool},未启用分类跳过。
        on_progress(dir_path, scanned_dirs): 进度回调(每批触发一次)。
        on_item(ScanItem): 单条命中回调(兼容旧接口,逐条转发,性能较差)。
        on_items(list[ScanItem]): 批量命中回调(每累计 _BATCH_ITEMS 项触发一次,推荐)。
        """
        if enabled_categories is None:
            enabled_categories = {k: True for k in self.rules.get("categories", {})}
        result = ScanResult()
        self.reset()

        pending: List[ScanItem] = []
        pending_lock = threading.Lock()
        dirs_lock = threading.Lock()
        err_lock = threading.Lock()
        futures_lock = threading.Lock()
        futures: set = set()

        def flush() -> None:
            """将累积的命中批量回传并汇入结果(在消费者线程内调用)。"""
            with pending_lock:
                if not pending:
                    return
                batch = pending[:]
                del pending[:]
            for it in batch:
                result.add(it)
            if on_items:
                on_items(batch)
            elif on_item:
                for it in batch:
                    on_item(it)

        def process_dir(dir_path: str, depth: int, low_parent: str) -> None:
            if self._cancel_event.is_set() or depth > max_depth:
                return
            # 仅对目录名做小写化,拼接父目录已小写的前缀,避免整路径重复 lower()
            low_dir = (low_parent + "\\" + dir_path.lower().rsplit("\\", 1)[-1]) \
                if low_parent else dir_path.lower()
            # 跳过巨型/无意义系统目录,加速并减少权限错误噪音
            if _is_skipped_dir(low_dir):
                return
            try:
                entries = os.scandir(dir_path)
            except (PermissionError, OSError) as exc:
                with err_lock:
                    result.errors.append(f"{dir_path}: {exc}")
                return
            with dirs_lock:
                result.scanned_dirs += 1
                dir_count = result.scanned_dirs
            local_hits: List[ScanItem] = []
            for entry in entries:
                if self._cancel_event.is_set():
                    break
                try:
                    # 单次 lstat 同时拿到类型/大小/mtime,避免 is_dir/is_file/stat 三次系统调用
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                if entry.is_dir(follow_symlinks=False):
                    with futures_lock:
                        futures.add(
                            executor.submit(process_dir, entry.path, depth + 1,
                                            low_dir))
                elif entry.is_file(follow_symlinks=False):
                    item = self._handle_file(entry, st, enabled_categories)
                    if item is not None:
                        local_hits.append(item)
            # 线程内本地累积,达到一定量再合并,减少锁竞争
            if local_hits:
                with pending_lock:
                    pending.extend(local_hits)
                    reached = len(pending) >= _BATCH_ITEMS
                if reached:
                    flush()
            # 每处理 _BATCH_DIRS 个目录上报一次进度
            if dir_count % _BATCH_DIRS == 0 and on_progress:
                on_progress(dir_path, dir_count)

        def consume() -> None:
            while True:
                done = flush_signal.get()
                if done is None:        # 哨兵:扫描结束
                    break
                flush()

        flush_signal: "queue.Queue[Optional[int]]" = queue.Queue()
        consumed = threading.Thread(target=consume, daemon=True)
        consumed.start()

        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            for drive in drives:
                with futures_lock:
                    futures.add(executor.submit(process_dir, drive, 0, ""))
            # 主线程等待:所有目录任务完成(或用户取消且无在途任务)。
            # 用 notify_done 事件替代固定 0.5s 轮询,任务一完成立即唤醒,降低空转与延迟。
            while True:
                with futures_lock:
                    if not futures:
                        break
                    current = set(futures)
                if self._cancel_event.is_set() and not current:
                    break
                done, _ = wait(current, timeout=0.2, return_when=FIRST_COMPLETED)
                with futures_lock:
                    futures -= done
                    if self._cancel_event.is_set() and not futures:
                        break
                flush_signal.put(1)   # 周期性唤醒消费者回传

        # 所有目录任务已结束,通知消费者收尾
        flush_signal.put(None)
        consumed.join()
        flush()  # 回传剩余命中

        if self._cancel_event.is_set():
            result.cancelled = True
        return result

    def _handle_file(self, entry, st, enabled: Dict[str, bool]) -> Optional[ScanItem]:
        """分类命中则返回 ScanItem,否则 None。st 由调用方一次性 stat 传入,避免重复系统调用。"""
        size = st.st_size
        mtime = st.st_mtime
        name = entry.name
        ext = os.path.splitext(name)[1].lower()
        cat = self.classify(entry.path.lower(), name.lower(), ext)
        if cat and enabled.get(cat, True):
            label = self.rules["categories"][cat].get("label", cat)
            return ScanItem(path=entry.path, size=size, category=cat,
                            category_label=label, mtime=mtime)
        return None
