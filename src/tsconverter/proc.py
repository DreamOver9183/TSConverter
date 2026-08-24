"""跨平台的子行程呼叫細節。

舊版 ``src/app.py`` 把 ``creationflags=CREATE_NO_WINDOW`` 無條件傳給
``subprocess.run``，在非 Windows 平台會直接丟 ``ValueError``，導致轉檔邏輯
完全無法在 Linux／CI 上測試。同時它用 ``encoding="utf-8"`` 卻沒有指定
``errors``，只要 FFmpeg 吐出非 UTF-8 位元組（zh-TW Windows 很常見）就會
``UnicodeDecodeError`` 崩潰。這個模組把兩個問題集中修掉。
"""

from __future__ import annotations

import subprocess

#: Windows 上隱藏 console 視窗；其他平台必須是 0，否則 subprocess 會拒絕。
CREATION_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)

#: 所有 FFmpeg 子行程共用的文字解碼設定。``errors="replace"`` 是關鍵：
#: 寧可看到一個 U+FFFD，也不要整個轉檔因為解碼例外而中止。
TEXT_IO = {
    "text": True,
    "encoding": "utf-8",
    "errors": "replace",
}


def popen(cmd: list[str], **kwargs) -> subprocess.Popen:
    """以專案統一的設定開一個子行程。"""
    return subprocess.Popen(cmd, creationflags=CREATION_FLAGS, **TEXT_IO, **kwargs)


def run(cmd: list[str], timeout: float | None = None, **kwargs) -> subprocess.CompletedProcess:
    """以專案統一的設定跑完一個子行程並取回輸出。"""
    return subprocess.run(
        cmd,
        capture_output=True,
        timeout=timeout,
        creationflags=CREATION_FLAGS,
        **TEXT_IO,
        **kwargs,
    )
