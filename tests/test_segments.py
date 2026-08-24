"""片段連續性判斷與合併清單的測試。"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from tsconverter.probe import MediaInfo
from tsconverter.segments import (
    group_continuous,
    start_time_of,
    write_concat_list,
)


def info(path: Path, creation: str | None, duration: float | None = 60.0) -> MediaInfo:
    return MediaInfo(
        path=path, video_codec="h264", audio_codec="aac",
        duration=duration, creation_time=creation,
    )


def at(minute: int, second: int = 0) -> str:
    return f"2024-05-21T17:{minute:02d}:{second:02d}.000000Z"


class TestStartTime:
    def test_prefers_container_metadata(self, tmp_path: Path) -> None:
        path = tmp_path / "2020_0101_000000.ts"
        path.write_bytes(b"x")
        result = start_time_of(path, info(path, at(3, 1)))
        assert result == datetime(2024, 5, 21, 17, 3, 1, tzinfo=timezone.utc)

    @pytest.mark.parametrize(
        "name",
        ["2024_0521_170301_012.ts", "20240521170301.ts", "REC_20240521_170301.ts",
         "2024-05-21_17-03-01.ts"],
    )
    def test_falls_back_to_filename_timestamp(self, tmp_path: Path, name: str) -> None:
        """各家行車紀錄器的命名習慣不同，但時間戳格式大同小異。"""
        path = tmp_path / name
        path.write_bytes(b"x")
        result = start_time_of(path, info(path, None))
        assert result == datetime(2024, 5, 21, 17, 3, 1, tzinfo=timezone.utc)

    def test_falls_back_to_mtime(self, tmp_path: Path) -> None:
        path = tmp_path / "no_timestamp_here.ts"
        path.write_bytes(b"x")
        assert start_time_of(path, info(path, None)) is not None

    def test_malformed_creation_time_does_not_crash(self, tmp_path: Path) -> None:
        path = tmp_path / "clip.ts"
        path.write_bytes(b"x")
        assert start_time_of(path, info(path, "not a timestamp")) is not None


class TestGrouping:
    @pytest.fixture
    def clips(self, tmp_path: Path) -> list[Path]:
        paths = []
        for n in range(1, 5):
            path = tmp_path / f"clip{n}.ts"
            path.write_bytes(b"x")
            paths.append(path)
        return paths

    def test_back_to_back_clips_form_one_group(self, clips: list[Path]) -> None:
        """每段 60 秒、首尾相接，應該併成一趟行程。"""
        infos = {p: info(p, at(n)) for n, p in enumerate(clips)}
        groups = group_continuous(clips, infos)
        assert len(groups) == 1
        assert groups[0].files == clips
        assert not groups[0].is_single

    def test_large_gap_splits_groups(self, clips: list[Path]) -> None:
        """中間隔了半小時，那是另一趟行程。"""
        times = [at(0), at(1), at(40), at(41)]
        infos = {p: info(p, t) for p, t in zip(clips, times, strict=True)}
        groups = group_continuous(clips, infos)
        assert len(groups) == 2
        assert [len(g.files) for g in groups] == [2, 2]

    def test_small_gap_still_counts_as_continuous(self, clips: list[Path]) -> None:
        """換檔時的幾秒寫入延遲不該被當成不同行程。"""
        infos = {
            clips[0]: info(clips[0], at(0, 0)),
            clips[1]: info(clips[1], at(1, 3)),  # 慢了 3 秒
        }
        groups = group_continuous(clips[:2], infos)
        assert len(groups) == 1

    def test_unknown_duration_breaks_the_chain(self, clips: list[Path]) -> None:
        """長度不明就無法推算下一段該何時開始，寧可不合併。"""
        infos = {
            clips[0]: info(clips[0], at(0), duration=None),
            clips[1]: info(clips[1], at(1)),
        }
        groups = group_continuous(clips[:2], infos)
        assert len(groups) == 2

    def test_missing_probe_info_never_merges(self, clips: list[Path]) -> None:
        groups = group_continuous(clips, {p: None for p in clips})
        assert len(groups) == len(clips)
        assert all(g.is_single for g in groups)

    def test_single_file_stays_single(self, clips: list[Path]) -> None:
        groups = group_continuous(clips[:1], {clips[0]: info(clips[0], at(0))})
        assert len(groups) == 1
        assert groups[0].is_single


class TestOutputNaming:
    def test_single_file_keeps_its_name(self, tmp_path: Path) -> None:
        path = tmp_path / "clip1.ts"
        path.write_bytes(b"x")
        group = group_continuous([path], {path: info(path, at(0))})[0]
        assert group.output_stem() == "clip1"

    def test_merged_group_is_marked_in_the_filename(self, tmp_path: Path) -> None:
        """輸出檔名要看得出這是合併過的，以及併了幾段。"""
        paths = []
        for n in range(3):
            path = tmp_path / f"clip{n}.ts"
            path.write_bytes(b"x")
            paths.append(path)
        infos = {p: info(p, at(n)) for n, p in enumerate(paths)}
        group = group_continuous(paths, infos)[0]
        assert group.output_stem() == "clip0__merged_3"


class TestConcatList:
    def test_writes_one_line_per_file(self, tmp_path: Path) -> None:
        paths = [tmp_path / f"clip{n}.ts" for n in range(3)]
        for path in paths:
            path.write_bytes(b"x")
        listing = write_concat_list(paths, tmp_path)
        lines = listing.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 3
        assert all(line.startswith("file '") for line in lines)

    def test_escapes_single_quotes_in_paths(self, tmp_path: Path) -> None:
        """帶單引號的檔名若不跳脫，concat demuxer 會解析錯誤。"""
        path = tmp_path / "it's a clip.ts"
        path.write_bytes(b"x")
        listing = write_concat_list([path], tmp_path)
        assert "'\\''" in listing.read_text(encoding="utf-8")

    def test_uses_absolute_paths(self, tmp_path: Path) -> None:
        path = tmp_path / "clip.ts"
        path.write_bytes(b"x")
        listing = write_concat_list([path], tmp_path)
        assert str(path.resolve()) in listing.read_text(encoding="utf-8")
