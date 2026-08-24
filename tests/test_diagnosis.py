"""診斷器的測試。

樣本都是 FFmpeg 真實會吐出來的字串。重點在於：**原因藏在中間，不在最後
一行** —— 舊版只取最後一行，所以永遠只會看到沒有資訊量的
``Conversion failed!``。
"""

from __future__ import annotations

from tsconverter.diagnosis import diagnose, stderr_tail

#: 一段完整的 FFmpeg 失敗輸出。真正的原因在倒數第三行，最後一行是廢話。
REAL_PCM_FAILURE = """\
Input #0, mpegts, from 'REC_0031.ts':
  Duration: 00:01:00.05, start: 1.400000, bitrate: 8123 kb/s
  Program 1
    Stream #0:0[0x100]: Video: h264 (High) ([27][0][0][0] / 0x001B), yuv420p, 1920x1080
    Stream #0:1[0x101]: Audio: pcm_s16le ([160][0][0][0] / 0x00A0), 48000 Hz, mono
Stream mapping:
  Stream #0:0 -> #0:0 (copy)
  Stream #0:1 -> #0:1 (copy)
[mp4 @ 0x5581e4a0] Could not find tag for codec pcm_s16le in stream #1, \
codec not currently supported in container
[out#0/mp4 @ 0x5581e300] Could not write header (incorrect codec parameters ?): \
Invalid argument
Conversion failed!
"""

REAL_DTS_FAILURE = """\
Input #0, mpegts, from 'clip.ts':
  Duration: 00:03:00.02, bitrate: 6000 kb/s
[mp4 @ 0x55f1] Application provided invalid, non monotonically increasing dts \
to muxer in stream 0: 145800 >= 141000
av_interleaved_write_frame(): Invalid argument
Conversion failed!
"""


class TestDiagnose:
    def test_finds_the_cause_not_the_last_line(self) -> None:
        """整段掃描，而不是只看最後一行 —— 這正是舊版壞掉的地方。"""
        assert REAL_PCM_FAILURE.strip().splitlines()[-1] == "Conversion failed!"
        result = diagnose(REAL_PCM_FAILURE)
        assert "pcm_s16le" in result.summary
        assert "MP4" in result.summary
        assert result.retryable

    def test_names_the_offending_codec(self) -> None:
        assert "pcm_s16le" in diagnose(REAL_PCM_FAILURE).summary

    def test_recognises_broken_timestamps(self) -> None:
        result = diagnose(REAL_DTS_FAILURE)
        assert "時間戳" in result.summary
        assert result.retryable

    def test_recognises_missing_codec_parameters(self) -> None:
        result = diagnose("[mpegts @ 0x1] could not find codec parameters for stream 0")
        assert "串流資訊" in result.summary

    def test_empty_output_file_is_not_retryable(self) -> None:
        """沒有任何串流的檔案再試幾段都一樣，不該繼續浪費時間。"""
        result = diagnose("[out#0/mp4 @ 0x7b] Output file does not contain any stream")
        assert result.retryable is False

    def test_missing_file_is_not_retryable(self) -> None:
        assert diagnose("sample.ts: No such file or directory").retryable is False

    def test_permission_denied_is_not_retryable(self) -> None:
        assert diagnose("out.mp4: Permission denied").retryable is False

    def test_disk_full_is_not_retryable(self) -> None:
        assert diagnose("av_write_frame(): No space left on device").retryable is False

    def test_corrupt_input_is_retryable(self) -> None:
        result = diagnose("[mpegts @ 0x1] Invalid data found when processing input")
        assert result.retryable is True

    def test_unrecognised_error_still_returns_something_useful(self) -> None:
        result = diagnose("something nobody has ever seen before")
        assert result.summary
        assert result.retryable is True

    def test_no_output_at_all(self) -> None:
        assert diagnose("").summary
        assert diagnose("   \n  ").summary

    def test_evidence_quotes_the_original_message(self) -> None:
        """回報問題時要能附上 FFmpeg 的原句。"""
        result = diagnose(REAL_PCM_FAILURE)
        assert result.evidence is not None
        assert "pcm_s16le" in result.evidence


class TestStderrTail:
    def test_keeps_the_last_lines(self) -> None:
        text = "\n".join(f"line {n}" for n in range(100))
        tail = stderr_tail(text, lines=5)
        assert tail.splitlines() == [f"line {n}" for n in range(95, 100)]

    def test_drops_blank_lines(self) -> None:
        assert stderr_tail("a\n\n\nb\n\n") == "a\nb"

    def test_keeps_far_more_than_one_line(self) -> None:
        """舊版只留 1 行，資訊全丟了。"""
        text = "\n".join(f"line {n}" for n in range(50))
        assert len(stderr_tail(text).splitlines()) == 20

    def test_short_input_is_returned_whole(self) -> None:
        assert stderr_tail("only one line") == "only one line"
