"""把行車紀錄器切碎的片段接回一整段行程。

行車紀錄器為了避免單一檔案過大、也為了循環覆寫，通常把錄影切成 1–3 分鐘
一個檔。一趟通勤可能就是四五十個 TS。使用者真正想要的往往是「這趟行程的
影片」，而不是四十個 MP4。

判斷連續性的依據依序是：ffprobe 讀到的 ``creation_time``、檔名裡的時間戳、
最後才是檔案的 mtime。只要前一段的結束時間與下一段的開始時間差距夠小，
就視為同一趟。
"""

from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .probe import MediaInfo

#: 兩段之間容許多少秒的空隙仍算連續。行車紀錄器換檔通常在 1 秒內完成，
#: 但有些機種會有幾秒的寫入延遲，所以放寬到 5 秒。
DEFAULT_GAP_TOLERANCE = 5.0

#: 從檔名抓時間戳。涵蓋常見的幾種行車紀錄器命名習慣，例如
#: ``2024_0521_170301_012.ts``、``20240521170301.ts``、``REC_20240521_170301.ts``。
_FILENAME_PATTERNS = [
    re.compile(r"(?P<Y>20\d{2})[_\-]?(?P<m>\d{2})[_\-]?(?P<d>\d{2})"
               r"[_\-tT]?(?P<H>\d{2})[_\-:]?(?P<M>\d{2})[_\-:]?(?P<S>\d{2})"),
]


def _parse_creation_time(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _parse_filename_time(name: str) -> datetime | None:
    for pattern in _FILENAME_PATTERNS:
        match = pattern.search(name)
        if match is None:
            continue
        try:
            return datetime(
                int(match.group("Y")),
                int(match.group("m")),
                int(match.group("d")),
                int(match.group("H")),
                int(match.group("M")),
                int(match.group("S")),
                tzinfo=timezone.utc,
            )
        except ValueError:
            continue
    return None


def start_time_of(path: Path, info: MediaInfo | None) -> datetime | None:
    """推測一個片段的開始時間。

    依序嘗試容器內的 ``creation_time``、檔名裡的時間戳、檔案 mtime。
    三者都問不出來就回 ``None``，呼叫端會把它當成不可合併。
    """
    from_metadata = _parse_creation_time(info.creation_time if info else None)
    if from_metadata is not None:
        return from_metadata

    from_name = _parse_filename_time(path.name)
    if from_name is not None:
        return from_name

    try:
        return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    except OSError:
        return None


@dataclass
class Group:
    """一組被判定為連續、應該合併輸出的片段。"""

    files: list[Path] = field(default_factory=list)
    start: datetime | None = None

    @property
    def is_single(self) -> bool:
        return len(self.files) <= 1

    def output_stem(self) -> str:
        """合併後的檔名主體。"""
        first = self.files[0].stem
        if self.is_single:
            return first
        return f"{first}__merged_{len(self.files)}"


def group_continuous(
    files: list[Path],
    infos: dict[Path, MediaInfo | None],
    gap_tolerance: float = DEFAULT_GAP_TOLERANCE,
) -> list[Group]:
    """把片段依時間連續性分組。

    Args:
        files: 已排序的來源檔案。
        infos: 每個檔案的探測結果（可以是 ``None``）。
        gap_tolerance: 容許的空隙秒數。

    Returns:
        分組結果。無法取得時間或長度的檔案會自成一組，寧可不合併，
        也不要把不相干的片段接在一起。
    """
    groups: list[Group] = []
    current: Group | None = None
    expected_next: datetime | None = None

    for path in files:
        info = infos.get(path)
        start = start_time_of(path, info)
        duration = info.duration if info else None

        joins = (
            current is not None
            and start is not None
            and expected_next is not None
            and abs((start - expected_next).total_seconds()) <= gap_tolerance
        )

        if joins and current is not None:
            current.files.append(path)
        else:
            current = Group(files=[path], start=start)
            groups.append(current)

        if start is not None and duration is not None:
            expected_next = start + timedelta(seconds=duration)
        else:
            # 長度不明就切斷連續性判斷，下一個檔案自成一組。
            expected_next = None

    return groups


def write_concat_list(files: list[Path], directory: Path | None = None) -> Path:
    """產生 concat demuxer 用的清單檔。

    路徑裡的單引號要跳脫成 ``'\\''``，否則帶引號的檔名會讓 FFmpeg 解析錯誤。
    """
    target_dir = directory or Path(tempfile.gettempdir())
    target_dir.mkdir(parents=True, exist_ok=True)

    # 這個檔案要活到 FFmpeg 讀完為止，所以不能用會自動刪除的暫存檔；
    # 呼叫端負責在轉檔結束後刪掉它。
    fd, name = tempfile.mkstemp(
        suffix=".txt", prefix="tsconverter_concat_", dir=target_dir
    )
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        for path in files:
            escaped = str(path.resolve()).replace("'", "'\\''")
            handle.write(f"file '{escaped}'\n")
    return Path(name)
