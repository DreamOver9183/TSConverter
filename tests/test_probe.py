"""ffprobe 輸出解析的測試。

用錄下來的真實 JSON，所以不需要安裝 ffprobe 也能跑。
"""

from __future__ import annotations

import json
from pathlib import Path

from tsconverter.probe import MediaInfo, parse_probe_output, probe

SAMPLE = Path("dashcam.ts")


def _payload(streams: list[dict], fmt: dict | None = None) -> str:
    return json.dumps({"streams": streams, "format": fmt or {}})


VIDEO_STREAM = {
    "codec_type": "video",
    "codec_name": "h264",
    "width": 1920,
    "height": 1080,
}
AUDIO_STREAM = {"codec_type": "audio", "codec_name": "pcm_s16le", "sample_rate": "48000"}
FORMAT = {
    "duration": "60.052000",
    "tags": {"creation_time": "2024-05-21T17:03:01.000000Z"},
}


class TestParseProbeOutput:
    def test_reads_codecs_and_duration(self) -> None:
        info = parse_probe_output(SAMPLE, _payload([VIDEO_STREAM, AUDIO_STREAM], FORMAT))
        assert info is not None
        assert info.video_codec == "h264"
        assert info.audio_codec == "pcm_s16le"
        assert info.duration == 60.052
        assert info.width == 1920
        assert info.height == 1080

    def test_reads_creation_time_for_segment_merging(self) -> None:
        info = parse_probe_output(SAMPLE, _payload([VIDEO_STREAM], FORMAT))
        assert info is not None
        assert info.creation_time == "2024-05-21T17:03:01.000000Z"

    def test_picks_the_first_stream_of_each_kind(self) -> None:
        """多節目的 TS 常有好幾條同類串流，只取第一條。"""
        second_video = {"codec_type": "video", "codec_name": "mpeg2video"}
        info = parse_probe_output(SAMPLE, _payload([VIDEO_STREAM, second_video]))
        assert info is not None
        assert info.video_codec == "h264"

    def test_video_only_source(self) -> None:
        info = parse_probe_output(SAMPLE, _payload([VIDEO_STREAM]))
        assert info is not None
        assert info.has_video and not info.has_audio
        assert not info.is_empty

    def test_no_streams_is_empty_not_none(self) -> None:
        """空檔要能和「探測失敗」區分開來 —— 兩者的處理方式不同。"""
        info = parse_probe_output(SAMPLE, _payload([]))
        assert info is not None
        assert info.is_empty

    def test_data_only_stream_counts_as_empty(self) -> None:
        """有些行車紀錄器會塞 GPS 之類的私有資料串流。"""
        stream = {"codec_type": "data", "codec_name": "bin_data"}
        info = parse_probe_output(SAMPLE, _payload([stream]))
        assert info is not None
        assert info.is_empty

    def test_zero_duration_is_treated_as_unknown(self) -> None:
        info = parse_probe_output(SAMPLE, _payload([VIDEO_STREAM], {"duration": "0"}))
        assert info is not None
        assert info.duration is None

    def test_garbage_duration_does_not_crash(self) -> None:
        info = parse_probe_output(SAMPLE, _payload([VIDEO_STREAM], {"duration": "N/A"}))
        assert info is not None
        assert info.duration is None

    def test_invalid_json_returns_none(self) -> None:
        assert parse_probe_output(SAMPLE, "not json at all") is None

    def test_missing_streams_key_returns_empty_info(self) -> None:
        info = parse_probe_output(SAMPLE, json.dumps({"format": {}}))
        assert info is not None
        assert info.is_empty

    def test_collects_all_stream_codecs(self) -> None:
        info = parse_probe_output(SAMPLE, _payload([VIDEO_STREAM, AUDIO_STREAM]))
        assert info is not None
        assert info.stream_codecs == ("h264", "pcm_s16le")


class TestProbe:
    def test_without_ffprobe_returns_none(self) -> None:
        """沒有 ffprobe 不是錯誤，只是資訊不足 —— 策略層會保守處理。"""
        assert probe(None, SAMPLE) is None

    def test_nonexistent_binary_returns_none(self, tmp_path: Path) -> None:
        assert probe(str(tmp_path / "nope"), SAMPLE) is None


class TestMediaInfoProperties:
    def test_is_empty_only_when_both_missing(self) -> None:
        assert MediaInfo(path=SAMPLE).is_empty
        assert not MediaInfo(path=SAMPLE, video_codec="h264").is_empty
        assert not MediaInfo(path=SAMPLE, audio_codec="aac").is_empty
