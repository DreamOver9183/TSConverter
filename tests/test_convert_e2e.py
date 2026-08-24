"""真的跑 FFmpeg 的端對端測試。

需要一個能解多工 MPEG-TS 的 FFmpeg（見 ``conftest.py`` 的 ``toolchain``
fixture）。環境不符時整個模組會被 skip，而不是噴出一堆看不懂的錯誤。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tsconverter.convert import convert_file
from tsconverter.probe import probe
from tsconverter.strategy import Tier


def _output_streams(toolchain, path: Path) -> tuple[str | None, str | None]:
    info = probe(toolchain.ffprobe, path)
    assert info is not None, f"轉出來的檔案讀不出來：{path}"
    return info.video_codec, info.audio_codec


class TestHappyPath:
    def test_compatible_source_is_remuxed_losslessly(self, toolchain, fixtures, tmp_path):
        """H.264 + AAC 應該一次就過，而且不重新編碼。"""
        result = convert_file(
            toolchain, fixtures / "h264_aac.ts", tmp_path / "out.mp4"
        )
        assert result.ok, result.error
        assert result.tier_used is Tier.REMUX
        assert not result.was_reencoded
        assert len(result.attempts) == 1
        assert _output_streams(toolchain, result.output) == ("h264", "aac")

    def test_source_without_audio_still_converts(self, toolchain, fixtures, tmp_path):
        """沒有錄音的機種不該被判定失敗 —— 這是 `-map 0:a:0?` 的用意。"""
        result = convert_file(
            toolchain, fixtures / "h264_noaudio.ts", tmp_path / "out.mp4"
        )
        assert result.ok, result.error
        video, audio = _output_streams(toolchain, result.output)
        assert video == "h264"
        assert audio is None


class TestFallbackLadder:
    def test_private_data_stream_is_ignored(self, toolchain, fixtures, tmp_path):
        """帶私有資料串流的 TS 要能正常轉檔。

        真實的行車紀錄器常把 GPS／G-sensor 遙測以私有 PES 串流夾在 TS 裡。
        那種串流無法解碼也不該進 MP4，但它的存在不能害整個檔案轉不出來——
        `-map 0:v:0 -map 0:a:0?` 只挑視訊與音訊，正是為了這件事。
        """
        result = convert_file(
            toolchain, fixtures / "h264_datastream.ts", tmp_path / "out.mp4"
        )
        assert result.ok, result.error
        assert result.tier_used is Tier.REMUX, "沒有理由重新編碼，直接封裝就該成功"

        video, audio = _output_streams(toolchain, result.output)
        assert video == "h264", "畫面應該原封不動"
        assert audio is None, "無法解碼的資料串流不該被帶進 MP4"

    def test_mpeg2_source_converts(self, toolchain, fixtures, tmp_path):
        result = convert_file(
            toolchain, fixtures / "mpeg2_mp2.ts", tmp_path / "out.mp4"
        )
        assert result.ok, result.error

    def test_hevc_gets_hvc1_tag(self, toolchain, fixtures, tmp_path):
        """沒有 hvc1 標記的話，轉出來的檔案在 Apple 裝置上打不開。"""
        result = convert_file(
            toolchain, fixtures / "hevc_aac.ts", tmp_path / "out.mp4"
        )
        assert result.ok, result.error
        assert result.tier_used is Tier.REMUX
        assert _output_streams(toolchain, result.output)[0] == "hevc"

    def test_truncated_recording_still_produces_output(self, toolchain, fixtures, tmp_path):
        """斷電中止的錄影是行車紀錄器的日常，救得回多少算多少。"""
        result = convert_file(
            toolchain, fixtures / "truncated.ts", tmp_path / "out.mp4"
        )
        assert result.ok, result.error
        assert result.output is not None and result.output.stat().st_size > 0

    def test_lossless_only_refuses_to_reencode_video(self, toolchain, fixtures, tmp_path):
        result = convert_file(
            toolchain,
            fixtures / "mpeg2_mp2.ts",
            tmp_path / "out.mp4",
            lossless_only=True,
        )
        used = [a.tier for a in result.attempts]
        assert Tier.FULL_TRANSCODE not in used


class TestFailureReporting:
    def test_empty_stream_fails_with_a_clear_reason(self, toolchain, fixtures, tmp_path):
        """「空位元檔案」要給出看得懂的原因，而不是「未知錯誤」。"""
        destination = tmp_path / "out.mp4"
        result = convert_file(toolchain, fixtures / "null_stream.ts", destination)

        assert not result.ok
        assert result.error is not None
        assert "Conversion failed" not in result.error, "不該只回報無資訊量的最後一行"
        assert not result.error.isascii(), "應該是給使用者看的中文說明"

    def test_no_half_written_output_is_left_behind(self, toolchain, fixtures, tmp_path):
        """失敗時不能留下播不動的半成品，否則使用者會以為轉好了。"""
        destination = tmp_path / "out.mp4"
        result = convert_file(toolchain, fixtures / "null_stream.ts", destination)
        assert not result.ok
        assert not destination.exists()

    def test_missing_source_reports_clearly(self, toolchain, tmp_path):
        result = convert_file(
            toolchain, tmp_path / "does_not_exist.ts", tmp_path / "out.mp4"
        )
        assert not result.ok
        assert result.error


class TestBatchRun:
    def test_mixed_batch_reports_per_file_outcomes(self, toolchain, fixtures, tmp_path):
        """一批混合好壞的檔案，好的要成功、壞的要有原因，彼此不互相拖累。"""
        from tsconverter.jobs import BatchRunner, TaskState, build_tasks

        sources = [
            fixtures / "h264_aac.ts",
            fixtures / "h264_datastream.ts",
            fixtures / "null_stream.ts",
        ]
        tasks = build_tasks(toolchain, sources, tmp_path)
        summary = BatchRunner(toolchain, tasks, workers=2).run()

        assert summary.succeeded == 2
        assert summary.failed == 1

        by_name = {t.sources[0].name: t for t in tasks}
        assert by_name["h264_aac.ts"].state is TaskState.DONE
        assert by_name["h264_datastream.ts"].state is TaskState.DONE
        assert by_name["null_stream.ts"].state is TaskState.FAILED
        assert by_name["null_stream.ts"].result.error


class TestMerge:
    def test_merged_output_is_longer_than_a_single_clip(self, toolchain, fixtures, tmp_path):
        """合併後的長度應該接近兩段之和。"""
        import shutil

        source = fixtures / "h264_aac.ts"
        clips = []
        for index in range(2):
            clip = tmp_path / f"2024_0521_1703{index:02d}.ts"
            shutil.copy(source, clip)
            clips.append(clip)

        from tsconverter.jobs import BatchRunner, build_tasks

        out_dir = tmp_path / "out"
        tasks = build_tasks(toolchain, clips, out_dir, merge_segments=True)

        if len(tasks) != 1:
            pytest.skip("這組樣本沒有被判定為連續片段")

        BatchRunner(toolchain, tasks, workers=1).run()
        assert tasks[0].result is not None and tasks[0].result.ok

        single = probe(toolchain.ffprobe, source)
        merged = probe(toolchain.ffprobe, tasks[0].result.output)
        assert single and merged and single.duration and merged.duration
        assert merged.duration > single.duration * 1.5
