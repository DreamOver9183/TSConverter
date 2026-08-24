#!/usr/bin/env python3
"""產生測試用的 MPEG-TS 檔案。

每個 fixture 都對應一種「同樣是 .ts 卻轉不動」的真實情境，用來驗證降級策略
真的有效。除了 ``null_stream.ts`` 之外都需要 FFmpeg。

用法::

    python tools/make_fixtures.py                 # 產生全部
    python tools/make_fixtures.py --only null     # 只產生不需要 FFmpeg 的那個
    python tools/make_fixtures.py --ffmpeg /path/to/ffmpeg
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "tests" / "fixtures"

#: MPEG-TS 封包固定 188 位元組。
TS_PACKET_SIZE = 188
#: 同步位元組，每個封包的第一個位元組都必須是這個值。
TS_SYNC_BYTE = 0x47
#: null packet 的 PID（13 bits 全為 1），規格保留給填充用。
TS_NULL_PID = 0x1FFF

DURATION = "2"
SIZE = "320x240"


def make_null_stream(path: Path, packets: int = 500) -> None:
    """產生一個「空位元檔案」——結構合法但沒有任何節目內容的 TS。

    這是 MPEG-TS 規格裡的 null packet（又叫 stuffing packet）：PID 0x1FFF、
    payload 全部填 0xFF，播放器與解多工器都應該直接略過。

    它的價值在於這是**純 Python 產生、不需要 FFmpeg** 的確定性檔案，任何
    環境都能重現。用來驗證轉檔器碰到「格式沒錯但空無一物」的檔案時，會給
    出清楚的訊息，而不是崩潰或吐出一個 0 位元組的 MP4。
    """
    # 4 位元組標頭：sync / (transport_error, payload_start, priority, PID高5位)
    # / PID低8位 / (scrambling, adaptation, continuity_counter)
    header = bytes(
        [
            TS_SYNC_BYTE,
            (TS_NULL_PID >> 8) & 0x1F,
            TS_NULL_PID & 0xFF,
            0x10,  # 只有 payload，continuity counter 固定為 0
        ]
    )
    packet = header + b"\xff" * (TS_PACKET_SIZE - len(header))
    assert len(packet) == TS_PACKET_SIZE

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(packet * packets)


def _ffmpeg_source_args() -> list[str]:
    """合成的畫面與聲音來源。"""
    return [
        "-f", "lavfi", "-i", f"testsrc=size={SIZE}:rate=15:duration={DURATION}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={DURATION}",
    ]


#: name -> 額外的編碼參數。``audio=None`` 代表不要音訊軌。
RECIPES: dict[str, dict] = {
    # 一切正常：Tier 1 直接封裝就會成功。
    "h264_aac": {
        "video": ["-c:v", "libx264", "-preset", "ultrafast"],
        "audio": ["-c:a", "aac"],
        "note": "H.264 + AAC，兩者都能直接封裝進 MP4。",
    },
    # MP2 音訊：新版 FFmpeg 能直接封裝，舊版不行。用來確認在舊環境上
    # 降級機制會接手，而不是整個檔案被判定失敗。
    "h264_mp2": {
        "video": ["-c:v", "libx264", "-preset", "ultrafast"],
        "audio": ["-c:a", "mp2"],
        "note": "H.264 + MP2 音訊，舊版 FFmpeg 需靠降級才能轉成功。",
    },
    # 更舊的機種：視訊也不相容，得整個重編。
    "mpeg2_mp2": {
        "video": ["-c:v", "mpeg2video", "-q:v", "5"],
        "audio": ["-c:a", "mp2"],
        "note": "MPEG-2 + MP2，老機種的典型組合。",
    },
    # 不錄音的機種：驗證 `-map 0:a:0?` 的 optional 標記有效。
    "h264_noaudio": {
        "video": ["-c:v", "libx264", "-preset", "ultrafast"],
        "audio": None,
        "note": "只有視訊沒有音訊，驗證 optional 音訊 map。",
    },
    # 私有資料串流：MPEG-TS 沒有承載 raw PCM 的標準方式，所以要求 pcm_s16le
    # 的結果是 FFmpeg 把它寫成一條無法解碼的 private data stream。
    # 這剛好模擬了真實行車紀錄器的常見結構——GPS／G-sensor 遙測就是以私有
    # PES 串流夾帶在 TS 裡。用來驗證這種串流會被正確忽略而不是造成失敗。
    "h264_datastream": {
        "video": ["-c:v", "libx264", "-preset", "ultrafast"],
        "audio": ["-c:a", "pcm_s16le"],
        "note": "H.264 + 私有資料串流（模擬 GPS 遙測），驗證資料串流被正確忽略。",
    },
    # HEVC：能直接封裝，但需要 hvc1 標記才能在 Apple 裝置上播放。
    "hevc_aac": {
        "video": ["-c:v", "libx265", "-preset", "ultrafast", "-x265-params", "log-level=none"],
        "audio": ["-c:a", "aac"],
        "note": "HEVC + AAC，驗證有沒有加上 -tag:v hvc1。",
    },
}


def build_with_ffmpeg(ffmpeg: str, name: str, recipe: dict, out_dir: Path) -> Path:
    """用 FFmpeg 產生一個 fixture。"""
    destination = out_dir / f"{name}.ts"
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    cmd += _ffmpeg_source_args()

    if recipe["audio"] is None:
        cmd += ["-map", "0:v:0"]
    else:
        cmd += ["-map", "0:v:0", "-map", "1:a:0"]

    cmd += recipe["video"]
    if recipe["audio"] is not None:
        cmd += recipe["audio"]

    cmd += ["-f", "mpegts", str(destination)]

    subprocess.run(cmd, check=True, capture_output=True, text=True, errors="replace")
    return destination


def make_truncated(source: Path, destination: Path, keep_ratio: float = 0.55) -> None:
    """把一個正常的 TS 從中間砍斷，模擬斷電中止的錄影。

    刻意切在非 188 的邊界上，讓最後一個封包也是殘缺的 —— 真實的斷電就是
    這樣，不會好心地切在封包邊界。
    """
    data = source.read_bytes()
    cut = int(len(data) * keep_ratio) + 71
    destination.write_bytes(data[:cut])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ffmpeg", default=shutil.which("ffmpeg"), help="ffmpeg 執行檔路徑")
    parser.add_argument("--out", type=Path, default=FIXTURE_DIR, help="輸出資料夾")
    parser.add_argument("--only", help="只產生名稱含此字串的 fixture")
    args = parser.parse_args()

    out_dir: Path = args.out
    out_dir.mkdir(parents=True, exist_ok=True)

    made: list[str] = []

    if args.only is None or "null" in args.only:
        null_path = out_dir / "null_stream.ts"
        make_null_stream(null_path)
        made.append(f"{null_path.name} ({null_path.stat().st_size:,} bytes, 純 Python)")

    if args.ffmpeg is None:
        print("找不到 ffmpeg，只產生了不需要它的 fixture。", file=sys.stderr)
        for item in made:
            print(f"  ✓ {item}")
        return 0 if made else 1

    for name, recipe in RECIPES.items():
        if args.only is not None and args.only not in name:
            continue
        try:
            path = build_with_ffmpeg(args.ffmpeg, name, recipe, out_dir)
        except subprocess.CalledProcessError as exc:
            print(f"  ✗ {name}: {exc.stderr.strip()[:200]}", file=sys.stderr)
            continue
        made.append(f"{path.name} ({path.stat().st_size:,} bytes) — {recipe['note']}")

    happy = out_dir / "h264_aac.ts"
    if happy.is_file() and (args.only is None or "trunc" in args.only):
        truncated = out_dir / "truncated.ts"
        make_truncated(happy, truncated)
        made.append(f"{truncated.name} ({truncated.stat().st_size:,} bytes) — 斷電中止的錄影")

    for item in made:
        print(f"  ✓ {item}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
