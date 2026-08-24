"""把 FFmpeg 的錯誤輸出翻譯成看得懂的原因。

舊版是這樣回報失敗的（``src/app.py:439``）::

    error_msg = result.stderr.splitlines()[-1] if result.stderr else "未知錯誤"

FFmpeg 的最後一行幾乎永遠是 ``Conversion failed!``，沒有任何資訊量；真正的
原因在上面 5–20 行。換句話說「原因不明」是程式自己造成的，不是 FFmpeg 沒說。
這個模組負責把那些訊息找出來並翻成中文。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: 失敗時保留多少行 stderr 給使用者展開細看。
STDERR_TAIL_LINES = 20


@dataclass(frozen=True)
class Diagnosis:
    """一次失敗的解讀結果。"""

    #: 給使用者看的一句話。
    summary: str
    #: 換一段轉檔方式有沒有機會解決。
    retryable: bool = True
    #: 對應到的 FFmpeg 原始訊息，方便回報問題時附上。
    evidence: str | None = None


_UNKNOWN = Diagnosis(
    summary="FFmpeg 回報了未分類的錯誤，請展開記錄查看原始訊息。",
    retryable=True,
)


def _codec_not_supported(match: re.Match[str]) -> Diagnosis:
    codec = match.group("codec")
    return Diagnosis(
        summary=(
            f"編碼 {codec} 無法直接封裝進 MP4 容器（MP4 沒有對應的 codec tag），"
            "需要重新編碼。"
        ),
        retryable=True,
    )


#: (正規表示式, 產生 Diagnosis 的函式)。順序即優先序，先命中先用。
_PATTERNS: list[tuple[re.Pattern[str], object]] = [
    (
        re.compile(r"Could not find tag for codec (?P<codec>[\w+-]+)", re.IGNORECASE),
        _codec_not_supported,
    ),
    (
        re.compile(r"Specified (?:sample|pixel) format .* is invalid", re.IGNORECASE),
        Diagnosis(
            summary="來源的取樣／像素格式不被目標編碼器接受，需要重新編碼。",
            retryable=True,
        ),
    ),
    (
        re.compile(r"non[- ]monotonic(?:ally)? (?:increasing )?dts", re.IGNORECASE),
        Diagnosis(
            summary=(
                "來源時間戳非單調遞增（常見於斷電中止的錄影），"
                "直接封裝會失敗，需要重建時間軸。"
            ),
            retryable=True,
        ),
    ),
    (
        re.compile(r"could not find codec parameters", re.IGNORECASE),
        Diagnosis(
            summary=(
                "檔案開頭缺少串流資訊，可能是從中間切開的片段，"
                "或錄影還沒寫完標頭就中斷了。"
            ),
            retryable=True,
        ),
    ),
    (
        re.compile(r"Output file (?:#\d+ )?does not contain any stream", re.IGNORECASE),
        Diagnosis(
            summary="檔案裡沒有任何可轉換的視訊或音訊串流（可能是空檔或只有填充封包）。",
            retryable=False,
        ),
    ),
    (
        re.compile(r"Invalid data found when processing input", re.IGNORECASE),
        Diagnosis(
            summary="檔案內容損毀，或根本不是有效的 MPEG-TS。",
            retryable=True,
        ),
    ),
    (
        re.compile(r"No such file or directory", re.IGNORECASE),
        Diagnosis(
            summary="找不到來源檔案，可能在轉檔期間被移動或刪除了。",
            retryable=False,
        ),
    ),
    (
        re.compile(r"Permission denied", re.IGNORECASE),
        Diagnosis(
            summary="沒有權限讀取來源或寫入輸出資料夾，請確認資料夾權限或防毒設定。",
            retryable=False,
        ),
    ),
    (
        re.compile(r"No space left on device", re.IGNORECASE),
        Diagnosis(
            summary="磁碟空間不足，無法寫入輸出檔。",
            retryable=False,
        ),
    ),
    (
        re.compile(r"Unknown encoder '(?P<codec>[\w+-]+)'", re.IGNORECASE),
        Diagnosis(
            summary="這個 FFmpeg 版本缺少所需的編碼器，請改用官方完整版建置。",
            retryable=False,
        ),
    ),
]


def diagnose(stderr: str) -> Diagnosis:
    """從 FFmpeg 的 stderr 找出失敗原因。

    掃描整段輸出而不是只看最後一行 —— 這正是舊版失去診斷能力的地方。
    """
    if not stderr.strip():
        return Diagnosis(summary="FFmpeg 沒有輸出任何訊息就結束了。", retryable=True)

    for pattern, factory in _PATTERNS:
        match = pattern.search(stderr)
        if match is None:
            continue
        diagnosis = factory(match) if callable(factory) else factory
        return Diagnosis(
            summary=diagnosis.summary,
            retryable=diagnosis.retryable,
            evidence=match.group(0),
        )

    return _UNKNOWN


def stderr_tail(stderr: str, lines: int = STDERR_TAIL_LINES) -> str:
    """保留最後幾行有內容的 stderr 供使用者展開查看。"""
    meaningful = [line for line in stderr.splitlines() if line.strip()]
    return "\n".join(meaningful[-lines:])
