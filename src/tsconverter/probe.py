"""用 ffprobe 讀出來源檔的實際內容。

行車紀錄器之間的差異幾乎都藏在這裡：同樣副檔名是 ``.ts``，裡面可能是
H.264+AAC，也可能是 MPEG-2+MP2，甚至是 PCM 音訊。先問清楚，才能決定要用
哪一段轉檔策略，而不是盲目地丟一次 ``-c copy`` 然後看它失敗。
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .proc import run

#: 探測用的參數。行車紀錄器的 TS 常常從中間切開、開頭沒有 PAT/PMT，或是
#: 前面有一大段沒有畫面的空白，預設的 probesize 根本讀不到串流資訊。
PROBE_ARGS = ["-probesize", "100M", "-analyzeduration", "200M"]

PROBE_TIMEOUT_SECONDS = 60


@dataclass(frozen=True)
class MediaInfo:
    """一個來源檔案的關鍵屬性。"""

    path: Path
    video_codec: str | None = None
    audio_codec: str | None = None
    duration: float | None = None
    width: int | None = None
    height: int | None = None
    creation_time: str | None = None
    stream_codecs: tuple[str, ...] = field(default_factory=tuple)

    @property
    def has_video(self) -> bool:
        return self.video_codec is not None

    @property
    def has_audio(self) -> bool:
        return self.audio_codec is not None

    @property
    def is_empty(self) -> bool:
        """檔案裡完全沒有可用的視訊或音訊串流。

        純 null packet 的 TS（見 ``tests/fixtures/null_stream.ts``）就是這種：
        格式合法、位元組正確，但沒有任何節目內容。這種檔案不管重試幾次都
        不可能轉出東西，應該直接給使用者明確訊息。
        """
        return not self.has_video and not self.has_audio


def _first_stream(streams: list[dict], kind: str) -> dict | None:
    for stream in streams:
        if stream.get("codec_type") == kind:
            return stream
    return None


def _as_float(value: object) -> float | None:
    try:
        result = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return result if result > 0 else None


def _as_int(value: object) -> int | None:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def parse_probe_output(path: Path, payload: str) -> MediaInfo | None:
    """把 ffprobe 的 JSON 轉成 :class:`MediaInfo`。

    抽成獨立函式是為了能用錄下來的 JSON 直接做單元測試，不必真的有 ffprobe。
    """
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return None

    streams = data.get("streams") or []
    if not isinstance(streams, list):
        return None

    video = _first_stream(streams, "video") or {}
    audio = _first_stream(streams, "audio") or {}
    fmt = data.get("format") or {}

    return MediaInfo(
        path=path,
        video_codec=video.get("codec_name"),
        audio_codec=audio.get("codec_name"),
        duration=_as_float(fmt.get("duration")) or _as_float(video.get("duration")),
        width=_as_int(video.get("width")),
        height=_as_int(video.get("height")),
        creation_time=(fmt.get("tags") or {}).get("creation_time"),
        stream_codecs=tuple(
            str(stream.get("codec_name")) for stream in streams if stream.get("codec_name")
        ),
    )


def probe(ffprobe: str | None, path: Path) -> MediaInfo | None:
    """探測一個檔案。

    回傳 ``None`` 代表「問不出來」——可能是沒有 ffprobe、檔案損毀，或超時。
    呼叫端要把它當成「未知」而不是「空的」：未知時策略層會保守地把三段
    轉檔方式全部試過。
    """
    if ffprobe is None:
        return None

    cmd = [
        ffprobe,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_streams",
        "-show_format",
        *PROBE_ARGS,
        str(path),
    ]

    try:
        result = run(cmd, timeout=PROBE_TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return None

    if result.returncode != 0:
        return None

    return parse_probe_output(path, result.stdout)
