"""定位、下載並驗證 FFmpeg 工具鏈。

與舊版相比有三個修正：

1. **同時取得 ffmpeg 與 ffprobe。** 新的轉檔引擎會先探測檔案內容再決定策略，
   沒有 ffprobe 就只能盲目重試，所以下載時兩個都要抽出來。
2. **原子寫入。** 先寫 ``*.part`` 再 rename，避免下載中斷留下半殘的執行檔，
   讓下次啟動誤判為「已經有了」。
3. **實際驗證。** 找到檔案不等於能跑（防毒隔離、架構不符、權限問題），
   所以會實跑一次 ``-version`` 才算數。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .proc import run

FFMPEG_DOWNLOAD_URL = (
    "https://github.com/BtbN/FFmpeg-Builds/releases/latest/download/"
    "ffmpeg-master-latest-win64-gpl.zip"
)

#: 需要從發佈包裡抽出來的執行檔（不含副檔名）。
REQUIRED_TOOLS = ("ffmpeg", "ffprobe")

ProgressCallback = Callable[[str], None]


class FFmpegUnavailableError(RuntimeError):
    """找不到可用的 FFmpeg，且自動下載也失敗。"""


@dataclass(frozen=True)
class Toolchain:
    """一組確認可執行的 FFmpeg 工具。

    ``ffprobe`` 允許是 ``None``：使用者的 PATH 上可能只有 ffmpeg。這種情況
    仍然可以轉檔，只是無法事先探測，策略層會退回「三段全試」。
    """

    ffmpeg: str
    ffprobe: str | None = None

    @property
    def can_probe(self) -> bool:
        return self.ffprobe is not None


def _exe(name: str) -> str:
    return f"{name}.exe" if os.name == "nt" else name


def app_base_dir() -> Path:
    """程式所在目錄；PyInstaller 打包後要看 ``sys.executable``。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent.parent


def cache_dir() -> Path:
    """自動下載的 FFmpeg 放哪裡。"""
    local_app_data = os.getenv("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "TSConverter"
    return Path(os.path.expanduser("~")) / ".cache" / "tsconverter"


def _is_runnable(path: str | os.PathLike[str] | None) -> bool:
    """實跑 ``-version`` 確認這個執行檔真的能用。"""
    if path is None or not Path(path).is_file():
        return False
    try:
        result = run([str(path), "-version"], timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def _search_locations() -> list[Path]:
    """依優先序列出可能放著工具的目錄。"""
    return [app_base_dir(), app_base_dir() / "bin", cache_dir()]


def find_tool(name: str) -> str | None:
    """在隨附目錄、快取目錄、系統 PATH 依序找一個工具。"""
    filename = _exe(name)
    for directory in _search_locations():
        candidate = directory / filename
        if _is_runnable(candidate):
            return str(candidate)

    on_path = shutil.which(name)
    if _is_runnable(on_path):
        return on_path
    return None


def resolve_toolchain() -> Toolchain | None:
    """找出現成可用的工具鏈；找不到 ffmpeg 就回 ``None``。"""
    ffmpeg = find_tool("ffmpeg")
    if ffmpeg is None:
        return None
    return Toolchain(ffmpeg=ffmpeg, ffprobe=find_tool("ffprobe"))


def _extract_tools(zip_path: Path, target_dir: Path, log: ProgressCallback) -> None:
    """從發佈用的 zip 裡把 ffmpeg 與 ffprobe 抽到 ``target_dir``。"""
    wanted = {f"bin/{_exe(name)}": name for name in REQUIRED_TOOLS}
    found: set[str] = set()

    with zipfile.ZipFile(zip_path) as archive:
        for member in archive.namelist():
            normalized = member.replace("\\", "/").lower()
            for suffix, tool in wanted.items():
                if normalized.endswith(suffix):
                    destination = target_dir / _exe(tool)
                    partial = destination.with_suffix(destination.suffix + ".part")
                    with archive.open(member) as source, open(partial, "wb") as sink:
                        shutil.copyfileobj(source, sink)
                    partial.replace(destination)
                    destination.chmod(0o755)
                    found.add(tool)
                    log(f"已取出 {_exe(tool)}")
                    break

    missing = set(REQUIRED_TOOLS) - found
    if "ffmpeg" in missing:
        raise FFmpegUnavailableError("下載內容中找不到 ffmpeg，無法繼續。")
    if missing:
        log(f"注意：發佈包中缺少 {', '.join(sorted(missing))}，將以降級模式運作。")


def download_toolchain(log: ProgressCallback) -> Toolchain:
    """下載官方 Windows 建置並抽出所需工具。"""
    if os.name != "nt":
        raise FFmpegUnavailableError(
            "自動下載目前只支援 Windows。請用套件管理員安裝 ffmpeg 與 ffprobe。"
        )

    target_dir = cache_dir()
    target_dir.mkdir(parents=True, exist_ok=True)

    zip_path = Path(tempfile.gettempdir()) / "tsconverter_ffmpeg.zip"
    log("未偵測到 FFmpeg，開始自動下載（首次啟動只需一次）。")

    try:
        with urllib.request.urlopen(FFMPEG_DOWNLOAD_URL, timeout=120) as response:
            total = int(response.headers.get("Content-Length", 0))
            downloaded = 0
            next_report = 10
            with open(zip_path, "wb") as sink:
                while chunk := response.read(1024 * 1024):
                    sink.write(chunk)
                    downloaded += len(chunk)
                    if total:
                        percent = int(downloaded * 100 / total)
                        if percent >= next_report:
                            log(f"FFmpeg 下載進度：{percent}%")
                            next_report = percent - percent % 10 + 10

        _extract_tools(zip_path, target_dir, log)
    finally:
        zip_path.unlink(missing_ok=True)

    toolchain = resolve_toolchain()
    if toolchain is None:
        raise FFmpegUnavailableError("FFmpeg 下載完成但無法執行，可能被防毒軟體隔離。")

    log("FFmpeg 已準備完成。")
    return toolchain


def ensure_toolchain(log: ProgressCallback = lambda _msg: None) -> Toolchain:
    """取得可用的工具鏈，必要時自動下載。

    Raises:
        FFmpegUnavailableError: 既找不到也下載不到。
    """
    toolchain = resolve_toolchain()
    if toolchain is not None:
        log(f"使用 FFmpeg：{toolchain.ffmpeg}")
        if not toolchain.can_probe:
            log("找不到 ffprobe，將無法事先探測檔案內容（轉檔仍可進行，只是較慢）。")
        return toolchain

    return download_toolchain(log)
