"""測試共用設定。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
TOOLS = ROOT / "tools"
for entry in (SRC, TOOLS):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(scope="session")
def fixtures() -> Path:
    return FIXTURE_DIR


def _can_demux_ts(ffmpeg: str) -> bool:
    """確認這個 FFmpeg 真的能讀 MPEG-TS。

    光是「檔案存在」不代表能用：靜態建置在某些沙箱環境裡讀 TS 會直接
    segfault。與其讓 e2e 測試炸成一堆看不懂的錯誤，不如先實測一次再決定
    要不要跑。
    """
    sample = FIXTURE_DIR / "h264_aac.ts"
    if not sample.is_file():
        return False
    try:
        result = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(sample), "-f", "null", "-"],
            capture_output=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


@pytest.fixture(scope="session")
def toolchain():
    """可用的工具鏈；沒有就 skip 掉需要它的測試。"""
    from tsconverter.ffmpeg import resolve_toolchain

    found = resolve_toolchain()
    if found is None:
        pytest.skip("找不到 ffmpeg")
    if not _can_demux_ts(found.ffmpeg):
        pytest.skip("這個環境的 ffmpeg 無法解多工 MPEG-TS")
    return found
