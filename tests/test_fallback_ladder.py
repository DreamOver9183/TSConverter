"""用假的 FFmpeg 驗證降級機制本身。

真正的端對端測試（``test_convert_e2e.py``）需要一個能解多工 MPEG-TS 的
FFmpeg，某些環境不具備。但降級的邏輯——哪一段失敗了、有沒有接著試下一段、
失敗訊息有沒有被完整保留、半成品有沒有被清掉——不該只能在那種環境下驗證。

所以這裡用一個腳本假扮 FFmpeg：它接受真實的參數、吐出真實的 stderr 訊息、
依照指定的規則成功或失敗。``convert_file`` 的程式碼路徑完全沒有被繞過，
包含 subprocess 處理、``-progress`` 解析與 stderr 收集。
"""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from tsconverter.convert import convert_file
from tsconverter.ffmpeg import Toolchain
from tsconverter.strategy import Tier

#: 假 FFmpeg。依環境變數決定要在哪些 tier 失敗。
#: 用 `-c copy` / `-c:v copy` / `libx264` 的出現與否來判斷自己被要求跑哪一段,
#: 和真的 FFmpeg 收到的參數一模一樣。
FAKE_FFMPEG = '''\
import os, sys

args = sys.argv[1:]
fail_tiers = set(os.environ.get("FAKE_FAIL_TIERS", "").split(","))

if "libx264" in args:
    tier = "full"
elif "-c:v" in args and args[args.index("-c:v") + 1] == "copy":
    tier = "audio"
else:
    tier = "remux"

# 模擬 -progress 的輸出，讓進度解析也被實際執行到。
if "-progress" in args:
    for us in (500000, 1000000, 2000000):
        print(f"out_time_us={us}", flush=True)
    print("progress=end", flush=True)

if tier in fail_tiers:
    sys.stderr.write(os.environ.get(f"FAKE_STDERR_{tier}", "generic failure\\n"))
    sys.stderr.write("Conversion failed!\\n")
    sys.exit(1)

# 成功時要真的產生輸出檔，convert_file 才不會誤判。
open(args[-1], "wb").write(b"fake mp4 payload")
sys.exit(0)
'''

PCM_STDERR = (
    "[mp4 @ 0x55] Could not find tag for codec pcm_s16le in stream #1, "
    "codec not currently supported in container\n"
    "[out#0/mp4 @ 0x55] Could not write header (incorrect codec parameters ?)\n"
)

DTS_STDERR = (
    "[mp4 @ 0x55] Application provided invalid, non monotonically increasing "
    "dts to muxer in stream 0: 145800 >= 141000\n"
)

NO_STREAM_STDERR = "[out#0/mp4 @ 0x7b] Output file does not contain any stream\n"


@pytest.fixture
def fake_ffmpeg(tmp_path: Path) -> Toolchain:
    """做一個假扮 FFmpeg 的可執行腳本。"""
    script = tmp_path / "fake_ffmpeg.py"
    script.write_text(FAKE_FFMPEG, encoding="utf-8")

    launcher = tmp_path / ("fake_ffmpeg.bat" if os.name == "nt" else "fake_ffmpeg")
    if os.name == "nt":
        body = f'@echo off\r\n"{sys.executable}" "{script}" %*\r\n'
    else:
        body = f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n'
    launcher.write_text(body, encoding="utf-8")

    if os.name != "nt":
        launcher.chmod(launcher.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)

    return Toolchain(ffmpeg=str(launcher), ffprobe=None)


def set_failures(monkeypatch, tiers: str, **stderrs: str) -> None:
    monkeypatch.setenv("FAKE_FAIL_TIERS", tiers)
    for tier, text in stderrs.items():
        monkeypatch.setenv(f"FAKE_STDERR_{tier}", text)


class TestLadderProgression:
    def test_succeeds_on_first_tier_without_retrying(self, fake_ffmpeg, tmp_path, monkeypatch):
        set_failures(monkeypatch, "")
        result = convert_file(fake_ffmpeg, tmp_path / "in.ts", tmp_path / "out.mp4")

        assert result.ok
        assert result.tier_used is Tier.REMUX
        assert len(result.attempts) == 1, "第一段就成功了，不該再試"

    def test_falls_back_to_audio_transcode(self, fake_ffmpeg, tmp_path, monkeypatch):
        """remux 因為音訊編碼失敗，第二段只重編音訊就該成功。"""
        set_failures(monkeypatch, "remux", remux=PCM_STDERR)
        result = convert_file(fake_ffmpeg, tmp_path / "in.ts", tmp_path / "out.mp4")

        assert result.ok
        assert result.tier_used is Tier.AUDIO_TRANSCODE
        assert [a.tier for a in result.attempts] == [Tier.REMUX, Tier.AUDIO_TRANSCODE]
        assert not result.was_reencoded, "畫面沒被動過"

    def test_falls_back_all_the_way_to_full_transcode(self, fake_ffmpeg, tmp_path, monkeypatch):
        set_failures(monkeypatch, "remux,audio", remux=DTS_STDERR, audio=DTS_STDERR)
        result = convert_file(fake_ffmpeg, tmp_path / "in.ts", tmp_path / "out.mp4")

        assert result.ok
        assert result.tier_used is Tier.FULL_TRANSCODE
        assert len(result.attempts) == 3
        assert result.was_reencoded, "整個重編過，應該標記為有畫質損失"

    def test_reports_failure_when_every_tier_fails(self, fake_ffmpeg, tmp_path, monkeypatch):
        set_failures(monkeypatch, "remux,audio,full", remux=DTS_STDERR,
                     audio=DTS_STDERR, full=DTS_STDERR)
        result = convert_file(fake_ffmpeg, tmp_path / "in.ts", tmp_path / "out.mp4")

        assert not result.ok
        assert len(result.attempts) == 3
        assert result.error and "時間戳" in result.error


class TestFailureHandling:
    def test_stops_early_on_a_non_retryable_failure(self, fake_ffmpeg, tmp_path, monkeypatch):
        """空檔重試幾次都一樣，認出來就該立刻停手。"""
        set_failures(monkeypatch, "remux,audio,full", remux=NO_STREAM_STDERR)
        result = convert_file(fake_ffmpeg, tmp_path / "in.ts", tmp_path / "out.mp4")

        assert not result.ok
        assert len(result.attempts) == 1, "不可重試的失敗不該再往下試"

    def test_error_is_the_diagnosis_not_the_last_stderr_line(
        self, fake_ffmpeg, tmp_path, monkeypatch
    ):
        """舊版只留最後一行，也就是沒有資訊量的 `Conversion failed!`。"""
        set_failures(monkeypatch, "remux,audio,full", remux=PCM_STDERR,
                     audio=PCM_STDERR, full=PCM_STDERR)
        result = convert_file(fake_ffmpeg, tmp_path / "in.ts", tmp_path / "out.mp4")

        assert result.error is not None
        assert "Conversion failed" not in result.error
        assert "pcm_s16le" in result.error

    def test_raw_ffmpeg_output_is_kept_for_the_user(self, fake_ffmpeg, tmp_path, monkeypatch):
        set_failures(monkeypatch, "remux,audio,full", remux=PCM_STDERR,
                     audio=PCM_STDERR, full=PCM_STDERR)
        result = convert_file(fake_ffmpeg, tmp_path / "in.ts", tmp_path / "out.mp4")

        assert result.error_detail is not None
        assert "Could not find tag" in result.error_detail
        assert len(result.error_detail.splitlines()) > 1, "不該只留一行"

    def test_half_written_output_is_removed(self, fake_ffmpeg, tmp_path, monkeypatch):
        """失敗時留下播不動的檔案，比直接失敗更糟。"""
        destination = tmp_path / "out.mp4"
        destination.write_bytes(b"stale content from an earlier run")

        set_failures(monkeypatch, "remux,audio,full", remux=DTS_STDERR,
                     audio=DTS_STDERR, full=DTS_STDERR)
        result = convert_file(fake_ffmpeg, tmp_path / "in.ts", destination)

        assert not result.ok
        assert not destination.exists()

    def test_missing_ffmpeg_binary_is_reported(self, tmp_path):
        broken = Toolchain(ffmpeg=str(tmp_path / "not_here"), ffprobe=None)
        result = convert_file(broken, tmp_path / "in.ts", tmp_path / "out.mp4")
        assert not result.ok
        assert result.error


class TestProgressReporting:
    def test_progress_reaches_one(self, fake_ffmpeg, tmp_path, monkeypatch):
        set_failures(monkeypatch, "")
        seen: list[float] = []
        convert_file(
            fake_ffmpeg,
            tmp_path / "in.ts",
            tmp_path / "out.mp4",
            on_progress=seen.append,
        )
        assert seen and seen[-1] == 1.0

    def test_progress_is_monotonic_within_a_tier(self, fake_ffmpeg, tmp_path, monkeypatch):
        from tsconverter.probe import MediaInfo

        set_failures(monkeypatch, "")
        seen: list[float] = []
        convert_file(
            fake_ffmpeg,
            tmp_path / "in.ts",
            tmp_path / "out.mp4",
            info=MediaInfo(path=tmp_path / "in.ts", video_codec="h264",
                           audio_codec="aac", duration=4.0),
            on_progress=seen.append,
        )
        assert seen == sorted(seen)
        assert any(0 < value < 1 for value in seen), "中途應該有部分進度"


class TestCancellation:
    def test_cancelled_before_start_does_nothing(self, fake_ffmpeg, tmp_path, monkeypatch):
        import threading

        set_failures(monkeypatch, "")
        cancel = threading.Event()
        cancel.set()

        result = convert_file(
            fake_ffmpeg, tmp_path / "in.ts", tmp_path / "out.mp4", cancel=cancel
        )
        assert result.cancelled
        assert not result.ok


class TestLosslessOnly:
    def test_refuses_to_reach_full_transcode(self, fake_ffmpeg, tmp_path, monkeypatch):
        set_failures(monkeypatch, "remux,audio", remux=DTS_STDERR, audio=DTS_STDERR)
        result = convert_file(
            fake_ffmpeg,
            tmp_path / "in.ts",
            tmp_path / "out.mp4",
            lossless_only=True,
        )
        assert not result.ok
        assert Tier.FULL_TRANSCODE not in [a.tier for a in result.attempts]
