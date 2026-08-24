"""使用者設定的持久化。

設定放在 ``%LOCALAPPDATA%/TSConverter/config.json``（非 Windows 則放
``~/.config/tsconverter``）。讀取一律不得拋例外——設定檔壞掉是小事，
不該讓程式開不起來。
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

CONFIG_FILENAME = "config.json"


def config_dir() -> Path:
    local_app_data = os.getenv("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "TSConverter"
    return Path(os.path.expanduser("~")) / ".config" / "tsconverter"


def default_workers() -> int:
    """預設同時跑幾個 FFmpeg。

    轉碼本身就吃滿 CPU，開太多只會互相搶資源反而更慢，所以取核心數的一半
    並封頂在 4。
    """
    cpu = os.cpu_count() or 2
    return max(1, min(4, cpu // 2))


@dataclass
class Settings:
    """使用者可調的選項。"""

    #: 同時進行的轉檔數。
    workers: int = 0
    #: 掃描資料夾時是否含子資料夾。
    recursive: bool = False
    #: 是否把時間連續的片段合併成單一 MP4。
    merge_segments: bool = False
    #: 只允許無損的轉檔方式，不做完整重新編碼。
    lossless_only: bool = False
    #: 上次使用的輸出資料夾（空字串代表放在來源旁邊）。
    output_dir: str = ""
    #: 介面外觀：system / dark / light。
    appearance: str = "system"

    def __post_init__(self) -> None:
        if self.workers <= 0:
            self.workers = default_workers()

    @classmethod
    def load(cls, path: Path | None = None) -> Settings:
        """讀取設定；任何問題都退回預設值。"""
        target = path or (config_dir() / CONFIG_FILENAME)
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()

        if not isinstance(raw, dict):
            return cls()

        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in raw.items() if k in known})

    def save(self, path: Path | None = None) -> None:
        """寫回設定；失敗就算了，不要打斷使用者的工作。"""
        target = path or (config_dir() / CONFIG_FILENAME)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(asdict(self), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError:
            pass
