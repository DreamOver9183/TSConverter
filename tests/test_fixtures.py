"""驗證測試用的 TS 檔案本身是正確的。

這一組測試完全不需要 FFmpeg —— 純粹檢查位元組。fixture 若壞掉，其他測試
的結果就沒有意義，所以先在這裡把關。
"""

from __future__ import annotations

from pathlib import Path

import pytest

import make_fixtures

TS_PACKET_SIZE = 188
TS_SYNC_BYTE = 0x47
TS_NULL_PID = 0x1FFF


def _packets(data: bytes):
    for offset in range(0, len(data) - TS_PACKET_SIZE + 1, TS_PACKET_SIZE):
        yield data[offset : offset + TS_PACKET_SIZE]


def _pid_of(packet: bytes) -> int:
    """從封包標頭取出 13 bits 的 PID。"""
    return ((packet[1] & 0x1F) << 8) | packet[2]


@pytest.fixture(scope="module")
def null_stream_bytes(fixtures: Path) -> bytes:
    path = fixtures / "null_stream.ts"
    assert path.is_file(), "缺少 null_stream.ts，請執行 tools/make_fixtures.py"
    return path.read_bytes()


class TestNullStream:
    """「空位元檔案」——結構合法但沒有任何節目內容的 TS。"""

    @pytest.fixture
    def data(self, null_stream_bytes: bytes) -> bytes:
        return null_stream_bytes

    def test_size_is_whole_packets(self, data: bytes) -> None:
        assert len(data) % TS_PACKET_SIZE == 0
        assert len(data) > 0

    def test_every_packet_starts_with_sync_byte(self, data: bytes) -> None:
        for index, packet in enumerate(_packets(data)):
            assert packet[0] == TS_SYNC_BYTE, f"第 {index} 個封包的同步位元組不對"

    def test_every_packet_is_a_null_packet(self, data: bytes) -> None:
        for index, packet in enumerate(_packets(data)):
            assert _pid_of(packet) == TS_NULL_PID, f"第 {index} 個封包的 PID 不是 0x1FFF"

    def test_payload_is_stuffing(self, data: bytes) -> None:
        for packet in _packets(data):
            assert set(packet[4:]) == {0xFF}

    def test_generator_is_deterministic(self, tmp_path: Path, data: bytes) -> None:
        """同樣的參數要產生位元完全相同的檔案，測試才可重現。"""
        regenerated = tmp_path / "again.ts"
        make_fixtures.make_null_stream(regenerated, packets=len(data) // TS_PACKET_SIZE)
        assert regenerated.read_bytes() == data


class TestGeneratedFixtures:
    """FFmpeg 產生的那些檔案的基本健全性。"""

    EXPECTED = [
        "h264_aac.ts",
        "h264_mp2.ts",
        "mpeg2_mp2.ts",
        "h264_noaudio.ts",
        "h264_datastream.ts",
        "hevc_aac.ts",
        "truncated.ts",
    ]

    @pytest.mark.parametrize("name", EXPECTED)
    def test_exists_and_non_empty(self, fixtures: Path, name: str) -> None:
        path = fixtures / name
        assert path.is_file(), f"缺少 {name}，請執行 tools/make_fixtures.py"
        assert path.stat().st_size > TS_PACKET_SIZE

    @pytest.mark.parametrize("name", EXPECTED)
    def test_starts_with_sync_byte(self, fixtures: Path, name: str) -> None:
        assert (fixtures / name).read_bytes()[0] == TS_SYNC_BYTE

    def test_truncated_is_shorter_and_not_packet_aligned(self, fixtures: Path) -> None:
        """斷電中止的錄影不會好心地切在封包邊界上。"""
        full = (fixtures / "h264_aac.ts").stat().st_size
        cut = (fixtures / "truncated.ts").stat().st_size
        assert cut < full
        assert cut % TS_PACKET_SIZE != 0
