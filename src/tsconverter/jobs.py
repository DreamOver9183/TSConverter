"""平行排程轉檔工作。

GUI 與 CLI 共用這一層：兩邊都只要提供 callback，就能拿到逐檔進度與結果。
所有回呼都在工作執行緒上被呼叫，GUI 端必須自己把它丟回主執行緒。
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from .convert import ConversionResult, convert_file
from .ffmpeg import Toolchain
from .probe import MediaInfo, probe
from .segments import Group, group_continuous, write_concat_list
from .strategy import Plan, Tier, plan_tiers


class TaskState(Enum):
    PENDING = "pending"
    PROBING = "probing"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class Task:
    """佇列裡的一筆工作。可能是單一檔案，也可能是一組要合併的片段。"""

    sources: list[Path]
    destination: Path
    state: TaskState = TaskState.PENDING
    progress: float = 0.0
    info: MediaInfo | None = None
    plan: Plan | None = None
    result: ConversionResult | None = None
    #: 合併模式下用的暫存清單檔，結束後要刪掉。
    _concat_list: Path | None = field(default=None, repr=False)

    @property
    def is_merge(self) -> bool:
        return len(self.sources) > 1

    @property
    def title(self) -> str:
        if self.is_merge:
            return f"{self.sources[0].name} 等 {len(self.sources)} 個片段"
        return self.sources[0].name

    @property
    def tier_used(self) -> Tier | None:
        return self.result.tier_used if self.result else None


@dataclass
class BatchSummary:
    """一整批工作的結果統計。"""

    succeeded: int = 0
    failed: int = 0
    cancelled: int = 0
    reencoded: int = 0

    @property
    def total(self) -> int:
        return self.succeeded + self.failed + self.cancelled


# 所有回呼都在工作執行緒上執行。
TaskCallback = Callable[[Task], None]
LogCallback = Callable[[str], None]
DoneCallback = Callable[[BatchSummary], None]


def _noop(*_args, **_kwargs) -> None:
    pass


def build_tasks(
    toolchain: Toolchain,
    sources: Sequence[Path],
    output_dir: Path,
    *,
    merge_segments: bool = False,
    on_log: LogCallback = _noop,
) -> list[Task]:
    """探測所有來源，必要時分組，產生工作清單。

    探測在這裡一次做完，因為合併判斷需要每個片段的長度與建立時間。
    """
    infos: dict[Path, MediaInfo | None] = {}
    for path in sources:
        infos[path] = probe(toolchain.ffprobe, path)

    if merge_segments:
        groups = group_continuous(list(sources), infos)
        merged = sum(1 for g in groups if not g.is_single)
        if merged:
            on_log(f"偵測到 {merged} 組連續片段，將合併輸出。")
    else:
        groups = [Group(files=[path]) for path in sources]

    tasks: list[Task] = []
    for group in groups:
        destination = output_dir / f"{group.output_stem()}.mp4"
        first_info = infos.get(group.files[0])
        tasks.append(
            Task(
                sources=list(group.files),
                destination=destination,
                info=first_info,
                plan=plan_tiers(first_info),
            )
        )
    return tasks


class BatchRunner:
    """平行跑一批工作，可隨時取消。"""

    def __init__(
        self,
        toolchain: Toolchain,
        tasks: list[Task],
        *,
        workers: int = 2,
        lossless_only: bool = False,
        on_task_update: TaskCallback = _noop,
        on_log: LogCallback = _noop,
        on_done: DoneCallback = _noop,
    ) -> None:
        self.toolchain = toolchain
        self.tasks = tasks
        self.workers = max(1, workers)
        self.lossless_only = lossless_only
        self.on_task_update = on_task_update
        self.on_log = on_log
        self.on_done = on_done

        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def cancel(self) -> None:
        """要求停止。進行中的 FFmpeg 會被終止，尚未開始的不會啟動。"""
        self._cancel.set()

    def start(self) -> threading.Thread:
        """在背景開始執行，立刻回傳。"""
        thread = threading.Thread(target=self.run, daemon=True)
        self._thread = thread
        thread.start()
        return thread

    def run(self) -> BatchSummary:
        """同步執行整批工作。"""
        summary = BatchSummary()

        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            futures: dict[Future, Task] = {
                pool.submit(self._run_one, task): task for task in self.tasks
            }

            for future, task in futures.items():
                try:
                    future.result()
                except Exception as exc:  # 單一檔案炸掉不該拖垮整批
                    task.state = TaskState.FAILED
                    task.result = ConversionResult(
                        source=task.sources[0], error=f"未預期的錯誤：{exc}"
                    )
                    self.on_task_update(task)

                if task.state is TaskState.DONE:
                    summary.succeeded += 1
                    if task.result and task.result.was_reencoded:
                        summary.reencoded += 1
                elif task.state is TaskState.CANCELLED:
                    summary.cancelled += 1
                else:
                    summary.failed += 1

        self.on_done(summary)
        return summary

    def _run_one(self, task: Task) -> None:
        if self._cancel.is_set():
            task.state = TaskState.CANCELLED
            self.on_task_update(task)
            return

        task.state = TaskState.RUNNING
        task.progress = 0.0
        self.on_task_update(task)

        source = task.sources[0]
        concat = False

        if task.is_merge:
            task._concat_list = write_concat_list(task.sources)
            source = task._concat_list
            concat = True

        def report(fraction: float) -> None:
            task.progress = fraction
            self.on_task_update(task)

        try:
            result = convert_file(
                self.toolchain,
                source,
                task.destination,
                info=task.info,
                plan=None if concat else task.plan,
                lossless_only=self.lossless_only,
                on_progress=report,
                on_log=lambda msg: self.on_log(f"{task.title}：{msg}"),
                cancel=self._cancel,
                concat=concat,
            )
        finally:
            if task._concat_list is not None:
                task._concat_list.unlink(missing_ok=True)
                task._concat_list = None

        task.result = result

        if result.cancelled:
            task.state = TaskState.CANCELLED
        elif result.ok:
            task.state = TaskState.DONE
            task.progress = 1.0
            note = "" if not result.was_reencoded else "（畫面已重新編碼）"
            self.on_log(f"完成：{task.title} — {result.tier_used.label}{note}")
        else:
            task.state = TaskState.FAILED
            self.on_log(f"失敗：{task.title} — {result.error}")

        self.on_task_update(task)


def summarize(summary: BatchSummary) -> str:
    """把統計結果講成一句話。"""
    parts = [f"成功 {summary.succeeded} 個"]
    if summary.reencoded:
        parts.append(f"其中 {summary.reencoded} 個經過重新編碼")
    if summary.failed:
        parts.append(f"失敗 {summary.failed} 個")
    if summary.cancelled:
        parts.append(f"已取消 {summary.cancelled} 個")
    return "，".join(parts) + "。"
