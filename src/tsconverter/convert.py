"""執行實際的轉檔，並在失敗時自動降級重試。

與舊版最大的差別有三個：

* 用 ``-progress pipe:1`` 讀出真實進度，而不是只能顯示「第 3 個／共 20 個」。
* 用環形緩衝保留**完整** stderr，失敗時才有東西可以診斷。
* 一段失敗會自動往下一段重試，而不是直接把檔案標成失敗。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .diagnosis import Diagnosis, diagnose, stderr_tail
from .ffmpeg import Toolchain
from .probe import MediaInfo, probe
from .proc import CREATION_FLAGS, TEXT_IO
from .strategy import Plan, Tier, needs_hvc1_tag, plan_tiers

#: 保留多少行 stderr。夠診斷用，又不會讓長時間轉檔吃掉記憶體。
STDERR_BUFFER_LINES = 400

ProgressCallback = Callable[[float], None]
LogCallback = Callable[[str], None]


def _noop_progress(_fraction: float) -> None:
    pass


def _noop_log(_message: str) -> None:
    pass


#: 所有 tier 共用的健壯性參數。這一組旗標本身就解掉了相當一部分
#: 「同樣是 TS 卻轉不動」的案例。
ROBUST_INPUT_ARGS = [
    "-fflags", "+genpts+discardcorrupt",  # 補上缺漏的時間戳、丟棄損毀封包
    "-err_detect", "ignore_err",          # 遇到壞封包繼續走，不要整檔放棄
    "-analyzeduration", "200M",           # 開頭缺 PAT/PMT 的片段需要看久一點
    "-probesize", "100M",
]

ROBUST_OUTPUT_ARGS = [
    "-avoid_negative_ts", "make_zero",    # 把負的時間戳歸零
    "-max_muxing_queue_size", "4096",     # 視訊音訊嚴重不同步時不要爆掉
    "-movflags", "+faststart",            # 讓 MP4 可以邊下載邊播
]

#: 明確選第一組視訊與音訊。``?`` 表示沒有音訊也不算錯 —— 有些行車紀錄器
#: 根本不錄音，舊版在這種檔案上會選到奇怪的串流。
STREAM_MAP_ARGS = ["-map", "0:v:0", "-map", "0:a:0?"]


@dataclass
class Attempt:
    """一段 tier 的嘗試結果。"""

    tier: Tier
    returncode: int
    stderr: str
    diagnosis: Diagnosis | None = None

    @property
    def ok(self) -> bool:
        return self.returncode == 0


@dataclass
class ConversionResult:
    """一個檔案最終的轉檔結果。"""

    source: Path
    output: Path | None = None
    tier_used: Tier | None = None
    attempts: list[Attempt] = field(default_factory=list)
    cancelled: bool = False
    #: 最終失敗時給使用者看的一句話。
    error: str | None = None
    #: 失敗時的 FFmpeg 原始輸出尾段。
    error_detail: str | None = None

    @property
    def ok(self) -> bool:
        return self.output is not None and self.tier_used is not None

    @property
    def was_reencoded(self) -> bool:
        """畫面有沒有被重新編碼（也就是有沒有畫質損失）。"""
        return self.tier_used is not None and not self.tier_used.is_lossless


def _codec_args(tier: Tier, hvc1: bool) -> list[str]:
    """一段 tier 對應的編碼參數。"""
    if tier is Tier.REMUX:
        args = ["-c", "copy"]
        if hvc1:
            # 不加這個標記，轉出來的 HEVC MP4 在 QuickTime／iPhone 上打不開。
            args += ["-tag:v", "hvc1"]
        return args

    if tier is Tier.AUDIO_TRANSCODE:
        args = ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
        if hvc1:
            args += ["-tag:v", "hvc1"]
        return args

    return [
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "20",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
    ]


def build_command(
    ffmpeg: str,
    source: Path,
    destination: Path,
    tier: Tier,
    *,
    hvc1: bool = False,
    concat: bool = False,
) -> list[str]:
    """組出一段 tier 的完整 FFmpeg 指令。

    抽成純函式，讓測試可以直接檢查參數是否正確，不必真的跑轉檔。
    """
    cmd = [ffmpeg, "-hide_banner", "-nostdin", "-y"]
    cmd += ROBUST_INPUT_ARGS

    if concat:
        # concat demuxer 需要 -safe 0 才能吃絕對路徑。
        cmd += ["-f", "concat", "-safe", "0"]

    cmd += ["-i", str(source)]
    cmd += STREAM_MAP_ARGS
    cmd += _codec_args(tier, hvc1)
    cmd += ROBUST_OUTPUT_ARGS
    cmd += ["-progress", "pipe:1", "-nostats", str(destination)]
    return cmd


def _parse_progress_line(line: str, duration: float | None) -> float | None:
    """把 ``-progress`` 的一行輸出換算成 0..1 的完成度。"""
    key, _, value = line.partition("=")
    key = key.strip()
    value = value.strip()

    if key == "progress" and value == "end":
        return 1.0

    if key != "out_time_us" or not duration:
        return None

    try:
        elapsed = int(value) / 1_000_000
    except ValueError:
        return None

    return max(0.0, min(elapsed / duration, 0.999))


def _run_attempt(
    cmd: Sequence[str],
    tier: Tier,
    duration: float | None,
    on_progress: ProgressCallback,
    cancel: threading.Event | None,
) -> Attempt:
    """跑一段 tier，邊跑邊回報進度。"""
    stderr_buffer: deque[str] = deque(maxlen=STDERR_BUFFER_LINES)

    process = subprocess.Popen(
        list(cmd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        creationflags=CREATION_FLAGS,
        **TEXT_IO,
    )

    def drain_stderr() -> None:
        assert process.stderr is not None
        for line in process.stderr:
            stderr_buffer.append(line.rstrip())

    stderr_thread = threading.Thread(target=drain_stderr, daemon=True)
    stderr_thread.start()

    try:
        assert process.stdout is not None
        for line in process.stdout:
            if cancel is not None and cancel.is_set():
                process.terminate()
                break
            fraction = _parse_progress_line(line, duration)
            if fraction is not None:
                on_progress(fraction)
    finally:
        process.wait()
        stderr_thread.join(timeout=5)

    return Attempt(
        tier=tier,
        returncode=process.returncode,
        stderr="\n".join(stderr_buffer),
    )


def convert_file(
    toolchain: Toolchain,
    source: Path,
    destination: Path,
    *,
    info: MediaInfo | None = None,
    plan: Plan | None = None,
    lossless_only: bool = False,
    on_progress: ProgressCallback = _noop_progress,
    on_log: LogCallback = _noop_log,
    cancel: threading.Event | None = None,
    concat: bool = False,
) -> ConversionResult:
    """轉一個檔案，需要時自動往下降級。

    Args:
        toolchain: 已驗證可用的 ffmpeg／ffprobe。
        source: 來源 TS（``concat=True`` 時是 concat 清單檔）。
        destination: 輸出的 MP4 路徑。
        info: 已經探測過的結果；沒給就自己探。
        plan: 已經算好的計畫；沒給就自己算。
        lossless_only: 只允許無損的段，不做完整重新編碼。
        cancel: 設定後會終止進行中的 FFmpeg。

    Returns:
        包含使用了哪一段、以及失敗時完整診斷的結果物件。
    """
    result = ConversionResult(source=source)

    if info is None and not concat:
        info = probe(toolchain.ffprobe, source)
    if plan is None:
        plan = plan_tiers(info)

    if plan.is_blocked:
        result.error = plan.blocked
        return result

    tiers = [t for t in plan.tiers if not (lossless_only and not t.is_lossless)]
    if not tiers:
        result.error = "在「僅無損」模式下沒有可用的轉檔方式，請關閉該選項後再試。"
        return result

    on_log(plan.reason)
    duration = info.duration if info else None
    hvc1 = needs_hvc1_tag(info)

    destination.parent.mkdir(parents=True, exist_ok=True)

    for tier in tiers:
        if cancel is not None and cancel.is_set():
            result.cancelled = True
            return result

        on_progress(0.0)
        cmd = build_command(
            toolchain.ffmpeg, source, destination, tier, hvc1=hvc1, concat=concat
        )

        try:
            attempt = _run_attempt(cmd, tier, duration, on_progress, cancel)
        except OSError as exc:
            result.error = f"無法啟動 FFmpeg：{exc}"
            return result

        if cancel is not None and cancel.is_set():
            result.cancelled = True
            _discard(destination)
            return result

        if attempt.ok:
            result.attempts.append(attempt)
            result.tier_used = tier
            result.output = destination
            on_progress(1.0)
            return result

        attempt.diagnosis = diagnose(attempt.stderr)
        result.attempts.append(attempt)
        # 這一段產生的半成品不能留，否則使用者會拿到播不動的檔案。
        _discard(destination)

        on_log(f"[{tier.label}] 失敗：{attempt.diagnosis.summary}")

        if not attempt.diagnosis.retryable:
            break

    last = result.attempts[-1] if result.attempts else None
    if last is not None and last.diagnosis is not None:
        result.error = last.diagnosis.summary
        result.error_detail = stderr_tail(last.stderr)
    else:
        result.error = "轉檔失敗，但 FFmpeg 沒有提供可辨識的原因。"

    return result


def _discard(path: Path) -> None:
    """刪掉失敗留下的半成品輸出檔。"""
    try:
        if path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
    except OSError:
        pass


def output_path_for(source: Path, output_dir: Path) -> Path:
    """來源 TS 對應的輸出 MP4 路徑。"""
    return output_dir / (source.stem + ".mp4")


def find_ts_files(root: Path, recursive: bool = False) -> list[Path]:
    """找出資料夾裡的 TS 檔。

    Args:
        root: 檔案或資料夾。傳檔案時直接回傳它自己。
        recursive: 是否含子資料夾。
    """
    if root.is_file():
        return [root] if root.suffix.lower() == ".ts" else []

    pattern = "**/*" if recursive else "*"
    files = [
        path
        for path in root.glob(pattern)
        if path.is_file() and path.suffix.lower() == ".ts"
    ]
    return sorted(files, key=lambda p: (str(p.parent).lower(), _natural_key(p.name)))


def _natural_key(name: str) -> list:
    """讓 ``clip2.ts`` 排在 ``clip10.ts`` 前面。"""
    return [
        int(part) if part.isdigit() else part.lower()
        for part in re.split(r"(\d+)", name)
    ]


def default_output_dir(sources: Sequence[Path]) -> Path:
    """沒有指定輸出位置時，放在來源旁邊的 ``Converted_MP4``。"""
    if not sources:
        return Path.cwd() / "Converted_MP4"
    base = sources[0].parent
    return base / "Converted_MP4"


def open_in_file_manager(path: Path) -> None:
    """用系統的檔案總管打開資料夾。"""
    try:
        if os.name == "nt":
            os.startfile(path)  # type: ignore[attr-defined]
        elif shutil.which("open"):
            subprocess.Popen(["open", str(path)])
        elif shutil.which("xdg-open"):
            subprocess.Popen(["xdg-open", str(path)])
    except OSError:
        pass
