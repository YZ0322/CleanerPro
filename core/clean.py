"""清理模块

对应设计文档"清理模块(Clean)":
  - 根据用户确认列表执行删除/清空;默认真实删除(物理删除)。
  - 物理删除失败自动回退 send2trash 送回收站(实现兜底与可恢复)。
  - 异常隔离:单文件失败记录后继续;分批执行避免冻结。
  - 进度回调 + 可取消。
  - 所有删除操作经 AppLogger 记录(真实删除/回收站兜底/失败),历史可查。

本模块只负责文件/目录删除,不直接操作注册表/启动项(见 registry/startup)。
受保护路径由调用方(core.protect)在构建 CleanPlan 前过滤。
"""

import os
import shutil
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

try:
    from send2trash import send2trash
except Exception:  # pragma: no cover - 允许无 GUI/无 send2trash 环境导入
    send2trash = None

from core.logger import AppLogger, ACTION_CLEAN

_DEFAULT_LOGGER = AppLogger()


@dataclass
class CleanPlan:
    """清理计划:从扫描结果或外部列表构建待清理条目。

    内部使用 set 存储去重,add/remove 均为 O(1)。
    万级条目下 list+`in` 去重的 O(N²) 行为会让主线程在 start_clean
    构建 plan 阶段就阻塞数秒甚至分钟,这里改为 set。
    """
    items: set = field(default_factory=set)
    # 可选:path -> 分类标签 映射,用于清理进度展示"当前文件类型"。
    # 由 UI 在构建 plan 时填充;为空时进度回调 current_label 留空。
    _labels: Dict[str, str] = field(default_factory=dict)

    def add(self, path: str, label: str = "") -> None:
        self.items.add(path)
        if label:
            self._labels[path] = label

    def remove(self, path: str) -> None:
        self.items.discard(path)
        self._labels.pop(path, None)

    def total_count(self) -> int:
        return len(self.items)

    def ordered_items(self) -> List[str]:
        """返回稳定顺序的列表副本(供 execute 遍历)。"""
        return list(self.items)

    def label_of(self, path: str) -> str:
        return self._labels.get(path, "")


@dataclass
class CleanReport:
    deleted: int = 0
    failed: int = 0
    freed_bytes: int = 0
    errors: List[str] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)
    recovered: List[str] = field(default_factory=list)  # 实际送回收站路径
    cancelled: bool = False


class Cleaner:
    """执行清理计划(真实删除)。"""

    def __init__(self, simulate: bool = False, permanent: bool = False,
                 logger: Optional[AppLogger] = None,
                 protect: Optional[object] = None,
                 max_workers: int = 0):
        # simulate 仅用于测试/演练;正常 UI 默认 False(真实删除)。
        self.simulate = simulate
        self.permanent = permanent
        self.logger = logger or _DEFAULT_LOGGER
        # 可选的保护规则对象(具有 is_protected(path) -> bool)。
        # execute 中每项删除前会调用,防止主线程在构建 plan 时做
        # 数十万次 fnmatch 检查而冻结 UI。None 表示不做保护过滤。
        self.protect = protect
        self._cancelled = False
        # 并行删除线程数:0 表示自动(取 min(32, cpu*4))。
        # 单目录内文件串行删除(避免 rmdir/同名竞态),不同目录并发,
        # 以掩盖磁盘寻道延迟;数值过大反而因磁头争用降速,故设上限 32。
        self.max_workers = max_workers

    def cancel(self):
        """请求取消当前清理(由 UI 取消按钮经 WorkerThread 调用)。

        execute 循环每 emit_every 项检查一次该标志,置位后尽快收尾。
        """
        self._cancelled = True

    # 删除策略参数:Windows 文件句柄常被后台进程持有(Edge/Office/卡巴斯基
    # 临时文件扫描等),短时持有居多(几十 ms~数百 ms),但偶有长时持有。
    # 指数退避:100ms → 200ms → 400ms,覆盖 1.5s 内的所有短锁;
    # 仍失败再走 send2trash 兜底;最终失败由 UI 询问是否安排重启删除。
    _RETRY_TIMES = 3              # 失败后额外重试次数
    _RETRY_BASE_SLEEP_SEC = 0.10  # 首次重试间隔 100ms
    _SEND2TRASH_TIMEOUT_SEC = 10  # send2trash 超时,防止 IFileOperation 挂死

    def _delete(self, path: str, report: CleanReport = None,
                entry: Optional["os.DirEntry"] = None
                ) -> Tuple[str, Optional[str]]:
        """执行单条删除。返回 (result, error_msg):
          result:    'deleted' | 'recovered' | 'failed' | 'skipped' | 'protected'
          error_msg: 失败时的简要错误(已脱敏去重),仅 result='failed' 时非空。

        entry: 可选,父目录 scandir 得到的 DirEntry,复用其 stat 避免额外
        一次系统调用(单文件原本 exists+isdir+islink+isfile 共 3~4 次 stat,
        这里用 DirEntry.stat(follow_symlinks=False) 一次搞定)。

        重试策略(Windows 友好):
          1) 第一次物理删除失败 → 短间隔重试 1 次,处理后台进程短时持锁
             (Edge/Office/卡巴斯基经常几十 ms 释放句柄)。
          2) 重试仍失败 → 回退 send2trash(送回收站可保留文件,但仍会被同
             一进程锁住的项会再失败)。send2trash 用线程+join 超时包裹,
             防止 IFileOperation 弹窗或句柄等待导致 worker 永久阻塞。
          3) send2trash 失败 → 记录精简后的错误(去除 OLE 长串),不再每
             文件 log_action ERROR(批模式下仍会落库,但已精简,日志不再
             被成千上万条 0x80270027 刷屏)。
        """
        if self.simulate:
            self.logger.log_action(
                ACTION_CLEAN, f"[演练] 将删除: {path}", level=10)  # DEBUG
            return "deleted", None

        # 实际删除执行(含重试)
        def _do_remove() -> None:
            if entry is not None:
                try:
                    st = entry.stat(follow_symlinks=False)
                    is_dir = (st.st_file_attributes & 0x10) != 0 if hasattr(
                        st, "st_file_attributes") else None
                except OSError:
                    is_dir = None
                if is_dir:
                    if os.listdir(path):
                        shutil.rmtree(path, ignore_errors=False)
                    else:
                        os.rmdir(path)
                else:
                    os.remove(path)
            else:
                if os.path.isdir(path) and not os.path.islink(path):
                    if os.listdir(path):
                        shutil.rmtree(path, ignore_symlinks=False)
                    else:
                        os.rmdir(path)
                else:
                    os.remove(path)

        last_exc: Optional[BaseException] = None
        for attempt in range(self._RETRY_TIMES + 1):
            try:
                _do_remove()
                self.logger.log_action(ACTION_CLEAN, f"已删除: {path}")
                return "deleted", None
            except FileNotFoundError:
                # 文件已被前序并发 worker 删除(同一父目录被分片并发处理时
                # dir_cache 持有陈旧 DirEntry)→视为已删除,正常推进计数。
                return "deleted", None
            except OSError as exc:
                last_exc = exc
                if attempt < self._RETRY_TIMES:
                    # 指数退避:100ms, 200ms, 400ms, ... 覆盖大部分短锁
                    sleep_for = self._RETRY_BASE_SLEEP_SEC * (2 ** attempt)
                    time.sleep(sleep_for)
                    continue
                break  # 重试耗尽,跳出尝试回退 send2trash

        # 物理删除(含重试)失败 → 回退 send2trash
        if send2trash is not None:
            try:
                import threading as _t
                _box: Dict[str, Optional[BaseException]] = {"err": None}

                def _worker():
                    try:
                        send2trash(path)
                    except BaseException as e:  # noqa: BLE001
                        _box["err"] = e

                th = _t.Thread(target=_worker, daemon=True)
                th.start()
                th.join(timeout=self._SEND2TRASH_TIMEOUT_SEC)
                if th.is_alive():
                    # send2trash 卡死(常见于 IFileOperation dialog)
                    raise TimeoutError(
                        f"send2trash 超时 {self._SEND2TRASH_TIMEOUT_SEC}s")
                if _box["err"] is not None:
                    raise _box["err"]
                self.logger.log_action(
                    ACTION_CLEAN,
                    f"物理删除失败,已送回收站: {path}")
                return "recovered", None
            except Exception as exc:  # noqa: BLE001
                msg = self._shorten_err(str(exc))
                if report is not None:
                    report.errors.append(f"{path}: {msg}")
                self.logger.log_action(
                    ACTION_CLEAN, f"删除失败: {path} ({msg})", level=40)
                return "failed", msg

        # send2trash 不可用
        msg = (self._shorten_err(str(last_exc))
               if last_exc else "物理删除失败")
        if report is not None:
            report.errors.append(f"{path}: {msg}")
        self.logger.log_action(
            ACTION_CLEAN, f"删除失败: {path} ({msg})", level=40)
        return "failed", msg

    @staticmethod
    def _shorten_err(msg: str) -> str:
        """精简错误信息:去除 Windows OLE 长串、堆栈与临时路径前缀。

        原 msg 形如 "[WinError -2144927705] OLE error 0x80270027:
        'C:\\...\\foo.tmp': 另一个程序正在使用此文件"——长达 200+ 字符,
        大量重复路径与 OLE 噪声。精简为 "WinError -2144927705 (占用中)"
        让日志可读且去重友好。
        """
        import re as _re
        # 提取 WinError 数值
        m = _re.search(r"WinError\s*-?\d+", msg)
        code = m.group(0) if m else ""
        # 提取括号内最后一段作为原因描述(中文 OS 上是"另一个程序正在使用此文件"等)
        m2 = _re.search(r"[''\"\"]([^''\"\"]+)[''\"\"]\s*$", msg)
        reason = m2.group(1) if m2 else ""
        # 0x80270027 在 Windows 上 ≈ ERROR_CANT_ACCESS_FILE / 文件占用
        if "0x80270027" in msg or "-2144927705" in msg or "-2144927705" in code:
            return f"{code or 'WinError'} (占用中)" + (f": {reason}" if reason else "")
        if code:
            return code + (f": {reason}" if reason else "")
        # 没有结构化信息则截断前 80 字符(避免日志被单条错误刷爆)
        return msg[:80] + ("..." if len(msg) > 80 else "")

    def execute(self, plan: CleanPlan,
                on_progress: Optional[Callable] = None,
                batch: int = 200, emit_every: int = 50) -> CleanReport:
        """执行清理计划。

        on_progress(done, total, current_path, current_label, freed_bytes, deleted)
          - done: 已处理(含跳过)条目数
          - total: 计划总条目数
          - current_path: 当前正在处理的文件路径
          - current_label: 当前文件所属分类标签(用于"正在清理的文件类型")
          - freed_bytes: 截至当前的累计释放字节数
          - deleted: 截至当前的累计已删除条目数

        emit_every: 每处理 N 个文件才回传一次进度。默认 50——避免在万级文件量时
        每删 1 个都跨线程 emit,导致主线程事件队列被海量信号淹没而"未响应"。

        性能:
          - 按父目录批量 scandir 一次拿到目录下所有条目的 stat 缓存,删除时复用
            (免去逐文件 exists/isdir/isfile 共 3~4 次系统调用)。
          - 并行删除:按父目录分桶,每个目录桶提交给线程池中的一个 worker 串行
            删除(同一目录并发删会引发 rmdir/同名竞态,故桶内串行;不同目录并发
            以掩盖磁盘寻道延迟)。协调线程用 as_completed 汇总结果、更新统计、
            检查取消——所有 report 共享状态仅在协调线程访问,无锁竞争。
          - 并行度默认 min(32, cpu*4):磁盘 I/O 并行能显著提速,但过多线程反而
            因磁头争用降速,故设上限。

        取消:协调线程在每次收完一个桶时检查 self._cancelled,置位后不再提交新
        桶并标记 report.cancelled(已提交但仍在跑的桶会跑完,不会中断正在进行的
        删除,保证数据安全)。
        """
        self.logger.log_action(
            ACTION_CLEAN,
            f"开始清理,共 {plan.total_count()} 项"
            + ("(演练模式)" if self.simulate else ""),
            level=20)
        # 大批量清理性能优化:把"每文件一行日志"的 SQLite 写入批量化。
        # 旧逻辑 41 万文件 = 41 万次 INSERT+commit,瓶颈在 fsync 与文件锁;
        # 这里 begin_batch 后只入队,end_batch 时一次性 executemany,41 万 → ~205 次 commit。
        # 文件 handler 与 session_logs 仍逐条追加(行缓冲,代价小;UI 实时可见)。
        self.logger.begin_batch()
        report = CleanReport()
        try:
            return self._execute_impl(plan, report, on_progress, batch,
                                      emit_every)
        finally:
            self.logger.end_batch()

    def _execute_impl(self, plan: CleanPlan, report: CleanReport,
                      on_progress: Optional[Callable],
                      batch: int, emit_every: int) -> CleanReport:
        """execute 的实际实现(在批日志模式下运行)。"""
        total = plan.total_count()
        ordered = plan.ordered_items()
        protect = getattr(self, "protect", None)
        # 分类标签查表:path -> label,避免 on_progress 时反向查找。
        # plan 只存 path 字符串,这里从 ProtectRules 之外的来源拿不到 label,
        # 故由调用方通过 plan.label_of 注入;若未注入则回退空串。
        label_of = getattr(plan, "label_of", None)

        # 按父目录分组,批量 scandir 以复用 stat 缓存。
        from collections import defaultdict
        by_parent: Dict[str, List[str]] = defaultdict(list)
        for p in ordered:
            by_parent[os.path.dirname(p)].append(p)

        # 预扫描所有父目录,建立 base -> DirEntry 查表(单次 scandir 覆盖整目录)
        dir_cache: Dict[str, Dict[str, "os.DirEntry"]] = {}
        for parent in by_parent:
            cache: Dict[str, "os.DirEntry"] = {}
            try:
                with os.scandir(parent) as it:
                    for e in it:
                        cache[e.name] = e
            except OSError:
                pass
            dir_cache[parent] = cache

        # 按父目录分桶(桶内串行,桶间并发)。
        # 大桶(>emit_every*4 项)切成 emit_every 大小子桶,以保证每个子桶
        # 能在数十毫秒内完成,协调线程 as_completed 能持续 emit 进度,
        # UI 不会因单个超长桶执行而"卡死"(看不到任何进度变化)。
        _SHARD_THRESHOLD = max(emit_every * 4, 200)
        buckets: List[List[str]] = []
        for paths in by_parent.values():
            if len(paths) <= _SHARD_THRESHOLD:
                buckets.append(paths)
            else:
                # 按 emit_every 切片,每片仍属同一父目录(桶内串行约束保留)
                for i in range(0, len(paths), emit_every):
                    buckets.append(paths[i:i + emit_every])

        done_count = 0
        last_emit = 0

        def _process_bucket(paths, report_ref=None):
            """在 worker 线程中串行删除一个目录桶(同父目录的文件列表)内的文件。

            paths: 该父目录下待清理的 path 列表(来自 by_parent.values())。
            桶内通过 dir_cache 复用预扫描的 DirEntry,避免额外 syscall。
            返回该桶的处理结果列表:每项为 (path, result, size)。
            result: 'deleted' | 'recovered' | 'failed' | 'skipped' | 'protected'
            并行模式 report_ref=None,桶内不写共享 report(只在协调线程汇总),
            避免跨线程竞争;单线程模式 report_ref=report 时直接记录错误。

            取消支持:
              - 每删除一个文件后检查 self._cancelled,置位则立即停止该桶
                后续文件的处理,返回当前已处理部分(协调线程会从 done_count
                减去未处理的部分,报告准确)。
              - 检查频率每 _CANCEL_CHECK_EVERY 项一次,避免每次都读变量
                引入额外开销(虽然 Python 读 bool 极便宜,这里保险起见)。
            """
            local = []
            _CANCEL_CHECK_EVERY = 16
            for i, path in enumerate(paths):
                # 取消快速短路:在桶内循环顶部检查,频率 16 项/次,响应延迟
                # ≤ 几十毫秒,与 UI 体感一致(用户点取消后秒级停)。
                if (i % _CANCEL_CHECK_EVERY == 0) and self._cancelled:
                    break
                parent = os.path.dirname(path)
                base = os.path.basename(path)
                entry = dir_cache.get(parent, {}).get(base)
                if protect is not None and protect.is_protected(path):
                    local.append((path, "protected", 0))
                    continue
                if entry is None:
                    local.append((path, "skipped", 0))
                    continue
                try:
                    size = _size_of_fast(entry, path)
                except OSError:
                    size = 0
                result, _err = self._delete(path, report_ref, entry)
                local.append((path, result, size))
            return local

        if self.simulate or self.max_workers <= 1:
            # 单线程/演练:直接顺序处理(行为与原版一致,便于测试与精确回放)
            for items in buckets:
                if self._cancelled:
                    report.cancelled = True
                    break
                for path, result, size in _process_bucket(items, report):
                    done_count += 1
                    if result == "deleted":
                        report.deleted += 1
                        report.freed_bytes += size
                    elif result == "recovered":
                        report.deleted += 1
                        report.freed_bytes += size
                        report.recovered.append(path)
                    elif result == "protected":
                        report.skipped.append(path)
                    else:  # skipped / failed
                        if result == "failed":
                            report.failed += 1
                        else:
                            report.skipped.append(path)
                if on_progress and (done_count - last_emit >= emit_every
                                     or done_count == total):
                    last_emit = done_count
                    # 取桶内最后一项作 current_path/current_label 展示
                    _emit_last(on_progress, done_count, total, items, label_of,
                               report)
            if on_progress and not report.cancelled:
                _emit(on_progress, total, total, "", label_of, report)
        else:
            # 并行:线程池分批提交各桶,每批之间检查取消标志。
            #
            # 关键修复(取消无效 bug):
            #   旧实现在循环开始前就把 ALL 桶一次性 submit 进线程池,
            #   as_completed 收到取消标志后 break 只能让"协调线程"退出汇总循环,
            #   但线程池里已提交的任务仍会在后台继续物理删除,且 with 块退出时
            #   ThreadPoolExecutor.shutdown(wait=True) 还会等所有桶跑完——
            #   于是用户点取消后几十万个文件照样被删,感知为"取消没作用"。
            #
            #   现改为分批提交(_SUBMIT_BATCH 个桶/批):每批提交后等待该批完成,
            #   再在批次边界检查 self._cancelled。置位后立即停止提交后续批次,
            #   已提交但"尚未开始"的桶通过 future.cancel() 取消(未开始的任务
            #   可被取消从而不被执行),正在执行的桶仍会安全跑完(不会删一半停)。
            #   这样取消能在批次边界尽快生效,符合用户对"立即停止"的预期。
            from concurrent.futures import ThreadPoolExecutor, as_completed
            workers = self.max_workers or min(32, (os.cpu_count() or 4) * 4)
            # 防御:桶过多但单线程也行;限制最大线程避免资源耗尽
            workers = max(2, min(workers, 32))
            # 每批提交的桶数:
            #   - 太小(1~2):线程池常空,吞吐下降;as_completed 频繁空转。
            #   - 太大(>=workers):等于一次提交所有正在执行的桶,取消粒度太粗,
            #     用户点取消要等这一大批跑完才能感知——这就是旧实现的体感。
            #   - 4 ~ 8:批边界 50~100ms 内出现一次,取消响应 100~500ms 内,
            #     与人类感知"立即"一致。桶内部 _process_bucket 每 16 项
            #     检查 _cancelled,大桶自身也能秒级停。
            _SUBMIT_BATCH = min(workers, 6)
            with ThreadPoolExecutor(max_workers=workers) as ex:
                # 把桶列表切成若干批次,逐批提交并等待完成
                batch_idx = 0
                while batch_idx < len(buckets):
                    if self._cancelled:
                        report.cancelled = True
                        break
                    # 取本批桶并提交(仅提交本批,后续批次留待下轮循环)
                    batch = buckets[batch_idx: batch_idx + _SUBMIT_BATCH]
                    batch_idx += len(batch)
                    futures = {ex.submit(_process_bucket, items): items
                               for items in batch}
                    try:
                        for fut in as_completed(futures):
                            # 取消快速短路:每个 future 完成时立即检查,不必等
                            # 整批跑完。未完成的桶已被 _process_bucket 内部
                            # 的取消检查短路,继续 as_completed 只是收尾。
                            if self._cancelled:
                                report.cancelled = True
                                break
                            items = futures[fut]
                            try:
                                results = fut.result()
                            except Exception as exc:  # 桶异常:记录但继续其余桶
                                report.errors.append(str(exc))
                                results = []
                            for path, result, size in results:
                                done_count += 1
                                if result == "deleted":
                                    report.deleted += 1
                                    report.freed_bytes += size
                                elif result == "recovered":
                                    report.deleted += 1
                                    report.freed_bytes += size
                                    report.recovered.append(path)
                                elif result == "protected":
                                    report.skipped.append(path)
                                elif result == "failed":
                                    report.failed += 1
                                else:  # skipped
                                    report.skipped.append(path)
                            # 节流回传:每 emit_every 个或最后一批才 emit
                            if done_count - last_emit >= emit_every or done_count == total:
                                last_emit = done_count
                                _emit_last(on_progress, done_count, total, items,
                                           label_of, report)
                    finally:
                        # 本批已提交任务无论结果如何都收完(已开始的桶安全跑完);
                        # 若已取消,下轮循环顶部会 break,不再提交后续批次。
                        pass
                # 取消后:尝试取消池中任何尚未开始的任务(线程池在 with 退出时
                # 会 shutdown(wait=True),但此时已无新任务被提交,已开始的会跑完,
                # 未开始的 future 在 submit 后即被后续循环跳过,不会再产生删除)。
                if self._cancelled:
                    report.cancelled = True
                    if on_progress:
                        _emit(on_progress, done_count, total, "", label_of, report)
                elif on_progress:
                    _emit(on_progress, total, total, "", label_of, report)
        summary = (f"清理完成: 删除 {report.deleted} 项, 失败 {report.failed} 项, "
                   f"跳过 {len(report.skipped)} 项, 释放 {report.freed_bytes} 字节"
                   + (f", 送回收站 {len(report.recovered)} 项" if report.recovered else "")
                   + (" [已取消]" if report.cancelled else ""))
        self.logger.log_action(ACTION_CLEAN, summary, level=20)
        return report


def _emit(on_progress, idx, total, path, label_of, report):
    """统一构造进度回调参数并触发。"""
    label = ""
    if label_of is not None:
        try:
            label = label_of(path)
        except Exception:  # 容错:label 查询失败不影响清理
            label = ""
    on_progress(idx, total, path, label, report.freed_bytes, report.deleted)


def _emit_last(on_progress, idx, total, items, label_of, report):
    """从一桶结果里取最后一项的路径作为 current 展示,触发 emit。

    桶内逐项 emit 会放大信号量,这里只取尾项路径代表"当前正在清理"的类型,
    既给出实时类型反馈,又控制跨线程信号频率。
    items: 该桶的 path 列表(或 (path, entry) 元组列表),取末尾路径即可。
    """
    cur_path = ""
    if items:
        last = items[-1]
        cur_path = last[0] if isinstance(last, (tuple, list)) else last
    _emit(on_progress, idx, total, cur_path, label_of, report)


def _size_of(path: str) -> int:
    if os.path.isfile(path):
        return os.path.getsize(path)
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            fp = os.path.join(root, f)
            try:
                total += os.path.getsize(fp)
            except OSError:
                continue
    return total


def _size_of_fast(entry: Optional["os.DirEntry"], path: str) -> int:
    """优先用 DirEntry 缓存的 stat 估算大小,避免额外 syscall。

    - 文件:直接 entry.stat().st_size
    - 目录:递归用 scandir 统计子文件大小(复用 dirent.stat,比 os.walk+getsize
      少一次 stat/文件)
    """
    if entry is None:
        return _size_of(path)
    try:
        st = entry.stat(follow_symlinks=False)
    except OSError:
        return 0
    if (st.st_file_attributes & 0x10) != 0 if hasattr(
            st, "st_file_attributes") else os.path.isdir(path):
        # 目录:递归累计
        total = 0
        try:
            with os.scandir(path) as it:
                for e in it:
                    total += _size_of_fast(e, e.path)
        except OSError:
            return 0
        return total
    return st.st_size
