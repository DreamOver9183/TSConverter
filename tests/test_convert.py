"""指令組裝、進度解析與檔案掃描的測試（不需要 FFmpeg）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from tsconverter.convert import (
    ROBUST_INPUT_ARGS,
    ROBUST_OUTPUT_ARGS,
    STREAM_MAP_ARGS,
    _parse_progress_line,
    build_command,
    default_output_dir,
    find_ts_files,
    output_path_for,
)
from tsconverter.strategy import Tier

SRC = Path("in.ts")
DST = Path("out.mp4")


def cmd(tier: Tier, **kwargs) -> list[str]:
    return build_command("ffmpeg", SRC, DST, tier, **kwargs)


class TestBuildCommand:
    @pytest.mark.parametrize("tier", list(Tier))
    def test_robustness_flags_always_present(self, tier: Tier) -> None:
        """這組旗標本身就解掉一部分「同樣是 TS 卻轉不動」的案例。"""
        built = cmd(tier)
        for flag in ROBUST_INPUT_ARGS + ROBUST_OUTPUT_ARGS:
            assert flag in built

    @pytest.mark.parametrize("tier", list(Tier))
    def test_audio_stream_is_optional(self, tier: Tier) -> None:
        """`0:a:0?` 的問號讓沒有錄音的行車紀錄器檔案不會被判定失敗。"""
        built = cmd(tier)
        assert "0:a:0?" in built
        for arg in STREAM_MAP_ARGS:
            assert arg in built

    @pytest.mark.parametrize("tier", list(Tier))
    def test_progress_is_requested(self, tier: Tier) -> None:
        built = cmd(tier)
        assert "-progress" in built
        assert built[built.index("-progress") + 1] == "pipe:1"

    def test_remux_copies_everything(self) -> None:
        built = cmd(Tier.REMUX)
        assert "-c" in built and built[built.index("-c") + 1] == "copy"
        assert "libx264" not in built

    def test_audio_tier_keeps_video_untouched(self) -> None:
        """只重編音訊，畫面必須位元無損。"""
        built = cmd(Tier.AUDIO_TRANSCODE)
        assert built[built.index("-c:v") + 1] == "copy"
        assert built[built.index("-c:a") + 1] == "aac"

    def test_full_tier_reencodes_video(self) -> None:
        built = cmd(Tier.FULL_TRANSCODE)
        assert built[built.index("-c:v") + 1] == "libx264"
        assert "yuv420p" in built

    def test_hvc1_tag_applied_when_requested(self) -> None:
        built = cmd(Tier.REMUX, hvc1=True)
        assert built[built.index("-tag:v") + 1] == "hvc1"

    def test_hvc1_tag_absent_by_default(self) -> None:
        assert "-tag:v" not in cmd(Tier.REMUX)

    def test_full_transcode_does_not_need_hvc1(self) -> None:
        """整個重編成 H.264 之後就沒有 HEVC 標記的問題了。"""
        assert "-tag:v" not in cmd(Tier.FULL_TRANSCODE, hvc1=True)

    def test_concat_mode_sets_demuxer_flags(self) -> None:
        built = cmd(Tier.REMUX, concat=True)
        assert built[built.index("-f") + 1] == "concat"
        assert built[built.index("-safe") + 1] == "0"

    def test_concat_flags_precede_input(self) -> None:
        """concat 的參數必須在 -i 之前，否則 FFmpeg 不認。"""
        built = cmd(Tier.REMUX, concat=True)
        assert built.index("-f") < built.index("-i")

    def test_output_is_last(self) -> None:
        assert cmd(Tier.REMUX)[-1] == str(DST)

    def test_overwrites_without_prompting(self) -> None:
        """沒有 -y 的話 FFmpeg 會停在 overwrite 提問上，GUI 就卡死了。"""
        assert "-y" in cmd(Tier.REMUX)

    def test_stdin_is_disabled(self) -> None:
        assert "-nostdin" in cmd(Tier.REMUX)


class TestProgressParsing:
    def test_computes_fraction_from_elapsed_time(self) -> None:
        assert _parse_progress_line("out_time_us=30000000", 60.0) == pytest.approx(0.5)

    def test_end_marker_reports_complete(self) -> None:
        assert _parse_progress_line("progress=end", 60.0) == 1.0

    def test_end_marker_works_without_known_duration(self) -> None:
        assert _parse_progress_line("progress=end", None) == 1.0

    def test_unknown_duration_yields_no_fraction(self) -> None:
        assert _parse_progress_line("out_time_us=30000000", None) is None

    def test_never_reports_complete_before_the_end_marker(self) -> None:
        """時間戳可能超出 probe 得到的長度，但進度條不該提早跳到 100%。"""
        assert _parse_progress_line("out_time_us=99000000", 60.0) < 1.0

    def test_irrelevant_lines_are_ignored(self) -> None:
        for line in ["frame=120", "bitrate=N/A", "speed=1.5x", "", "garbage"]:
            assert _parse_progress_line(line, 60.0) is None

    def test_malformed_value_does_not_crash(self) -> None:
        assert _parse_progress_line("out_time_us=N/A", 60.0) is None

    def test_negative_time_clamps_to_zero(self) -> None:
        assert _parse_progress_line("out_time_us=-5000000", 60.0) == 0.0


class TestFileDiscovery:
    @pytest.fixture
    def tree(self, tmp_path: Path) -> Path:
        (tmp_path / "clip1.ts").write_bytes(b"x")
        (tmp_path / "clip2.TS").write_bytes(b"x")
        (tmp_path / "clip10.ts").write_bytes(b"x")
        (tmp_path / "notes.txt").write_bytes(b"x")
        (tmp_path / "movie.mp4").write_bytes(b"x")
        nested = tmp_path / "day2"
        nested.mkdir()
        (nested / "clip3.ts").write_bytes(b"x")
        return tmp_path

    def test_finds_ts_files_case_insensitively(self, tree: Path) -> None:
        names = {p.name for p in find_ts_files(tree)}
        assert names == {"clip1.ts", "clip2.TS", "clip10.ts"}

    def test_non_recursive_by_default(self, tree: Path) -> None:
        assert "clip3.ts" not in {p.name for p in find_ts_files(tree)}

    def test_recursive_includes_subfolders(self, tree: Path) -> None:
        assert "clip3.ts" in {p.name for p in find_ts_files(tree, recursive=True)}

    def test_natural_sort_order(self, tree: Path) -> None:
        """clip2 要排在 clip10 前面，否則合併片段的順序會錯。"""
        names = [p.name for p in find_ts_files(tree)]
        assert names.index("clip2.TS") < names.index("clip10.ts")

    def test_single_file_returns_itself(self, tree: Path) -> None:
        assert find_ts_files(tree / "clip1.ts") == [tree / "clip1.ts"]

    def test_single_non_ts_file_returns_nothing(self, tree: Path) -> None:
        assert find_ts_files(tree / "notes.txt") == []


class TestOutputPaths:
    def test_swaps_extension_to_mp4(self) -> None:
        assert output_path_for(Path("a/clip.ts"), Path("out")) == Path("out/clip.mp4")

    def test_default_output_is_next_to_source(self) -> None:
        assert default_output_dir([Path("/videos/clip.ts")]) == Path("/videos/Converted_MP4")

    def test_default_output_with_no_sources(self) -> None:
        assert default_output_dir([]).name == "Converted_MP4"
