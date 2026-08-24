"""策略決策的測試。

這是整個修正的核心：對每個檔案該用哪幾段轉檔方式。純函式，不需要 FFmpeg。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tsconverter.probe import MediaInfo
from tsconverter.strategy import (
    MP4_COPYABLE_AUDIO,
    MP4_COPYABLE_VIDEO,
    Tier,
    is_audio_copyable,
    needs_hvc1_tag,
    plan_tiers,
)


def info(video: str | None = "h264", audio: str | None = "aac", **kwargs) -> MediaInfo:
    return MediaInfo(path=Path("sample.ts"), video_codec=video, audio_codec=audio, **kwargs)


class TestAudioCopyability:
    @pytest.mark.parametrize("codec", sorted(MP4_COPYABLE_AUDIO))
    def test_known_good_codecs_are_copyable(self, codec: str) -> None:
        assert is_audio_copyable(codec) is True

    @pytest.mark.parametrize(
        "codec",
        ["pcm_s16le", "pcm_alaw", "pcm_mulaw", "adpcm_ima_wav", "g722", "g726"],
    )
    def test_codecs_without_mp4_tag_are_not_copyable(self, codec: str) -> None:
        """這些格式 MP4 真的沒有對應的 codec tag，-c copy 必定失敗。"""
        assert is_audio_copyable(codec) is False

    def test_no_audio_counts_as_copyable(self) -> None:
        assert is_audio_copyable(None) is True

    def test_unknown_codec_is_optimistic(self) -> None:
        """未知編碼先試一次 remux —— 猜錯的成本比白白重新編碼低。"""
        assert is_audio_copyable("some_future_codec") is True


class TestPlanTiers:
    def test_fully_compatible_starts_with_remux(self) -> None:
        plan = plan_tiers(info("h264", "aac"))
        assert plan.tiers[0] is Tier.REMUX
        assert len(plan.tiers) == 3
        assert not plan.is_blocked

    def test_uncopyable_audio_skips_the_doomed_remux(self) -> None:
        """PCM 音訊注定 remux 失敗，直接從第二段開始省一次呼叫。"""
        plan = plan_tiers(info("h264", "pcm_s16le"))
        assert Tier.REMUX not in plan.tiers
        assert plan.tiers[0] is Tier.AUDIO_TRANSCODE
        assert "pcm_s16le" in plan.reason

    def test_uncopyable_video_goes_straight_to_full_transcode(self) -> None:
        plan = plan_tiers(info("vc1", "aac"))
        assert plan.tiers == (Tier.FULL_TRANSCODE,)

    def test_mp2_still_attempts_remux(self) -> None:
        """新版 FFmpeg 能直接封裝 MP2，舊版不行 —— 先試，失敗再降級。"""
        plan = plan_tiers(info("h264", "mp2"))
        assert plan.tiers[0] is Tier.REMUX

    def test_video_without_audio_is_fine(self) -> None:
        plan = plan_tiers(info("h264", None))
        assert plan.tiers[0] is Tier.REMUX

    def test_audio_only_source_skips_remux(self) -> None:
        plan = plan_tiers(info(None, "aac"))
        assert Tier.REMUX not in plan.tiers

    def test_empty_file_is_blocked_without_trying(self) -> None:
        """沒有任何串流的檔案不管重試幾次都不會成功，不該浪費時間。"""
        plan = plan_tiers(info(None, None))
        assert plan.is_blocked
        assert plan.tiers == ()
        assert plan.blocked is not None

    def test_unprobeable_file_tries_everything(self) -> None:
        """探測不出來時保守處理：三段都試過再說。"""
        plan = plan_tiers(None)
        assert plan.tiers == (Tier.REMUX, Tier.AUDIO_TRANSCODE, Tier.FULL_TRANSCODE)
        assert not plan.is_blocked

    @pytest.mark.parametrize("codec", sorted(MP4_COPYABLE_VIDEO))
    def test_every_copyable_video_codec_can_remux(self, codec: str) -> None:
        assert plan_tiers(info(codec, "aac")).tiers[0] is Tier.REMUX


class TestTierProperties:
    def test_only_full_transcode_loses_quality(self) -> None:
        assert Tier.REMUX.is_lossless
        assert Tier.AUDIO_TRANSCODE.is_lossless  # 畫面未動
        assert not Tier.FULL_TRANSCODE.is_lossless

    def test_every_tier_has_a_chinese_label(self) -> None:
        for tier in Tier:
            assert tier.label and not tier.label.isascii()


class TestHvc1Tag:
    def test_hevc_needs_the_tag(self) -> None:
        """不加 hvc1，轉出來的檔案在 QuickTime / iPhone 上打不開。"""
        assert needs_hvc1_tag(info("hevc", "aac")) is True

    def test_h264_does_not(self) -> None:
        assert needs_hvc1_tag(info("h264", "aac")) is False

    def test_unknown_info_does_not(self) -> None:
        assert needs_hvc1_tag(None) is False
