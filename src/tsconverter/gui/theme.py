"""介面的設計 token。

舊版把十幾個 hex 色碼直接散在 ``build_layout`` 裡，改一個顏色要翻遍整個
函式。這裡把顏色、字級、間距、圓角集中管理，並且全部寫成
``(淺色, 深色)`` 的形式 —— CustomTkinter 會依當前外觀自動選用，所以深淺
兩種模式不必寫兩套版面。
"""

from __future__ import annotations

import platform

# --- 間距 ---------------------------------------------------------------
# 統一用 4 的倍數，讓版面有一致的節奏感。
SPACE_XS = 4
SPACE_S = 8
SPACE_M = 12
SPACE_L = 20
SPACE_XL = 28

# --- 圓角 ---------------------------------------------------------------
RADIUS_CARD = 12
RADIUS_CONTROL = 8
RADIUS_PILL = 999

# --- 顏色 (淺色, 深色) ----------------------------------------------------
BG_WINDOW = ("#f4f6f9", "#15181d")
BG_PANEL = ("#ffffff", "#1c2027")
BG_CARD = ("#ffffff", "#21262e")
BG_CARD_HOVER = ("#f0f3f7", "#272d36")
BG_INSET = ("#eef1f5", "#12151a")

TEXT_PRIMARY = ("#111418", "#e8edf3")
TEXT_SECONDARY = ("#5c6773", "#9aa7b6")
TEXT_MUTED = ("#8b96a3", "#6c7885")

BORDER_SUBTLE = ("#dfe4ea", "#2c333d")

ACCENT = ("#2563eb", "#3b82f6")
ACCENT_HOVER = ("#1d4ed8", "#2563eb")

SUCCESS = ("#16a34a", "#22c55e")
SUCCESS_HOVER = ("#15803d", "#16a34a")

WARNING = ("#d97706", "#f59e0b")
DANGER = ("#dc2626", "#ef4444")
DANGER_HOVER = ("#b91c1c", "#dc2626")

NEUTRAL_BUTTON = ("#e5e9ef", "#2c333d")
NEUTRAL_BUTTON_HOVER = ("#d8dee6", "#363e4a")


def _font_family() -> str:
    """挑一個該平台上好看又一定裝得到的介面字體。"""
    system = platform.system()
    if system == "Windows":
        return "Segoe UI"
    if system == "Darwin":
        return "SF Pro Text"
    return "Noto Sans CJK TC"


def _mono_family() -> str:
    system = platform.system()
    if system == "Windows":
        return "Cascadia Mono"
    if system == "Darwin":
        return "SF Mono"
    return "DejaVu Sans Mono"


FONT_FAMILY = _font_family()
MONO_FAMILY = _mono_family()

# 字級用 (family, size, weight) 的形式，交給 gui.app 轉成 CTkFont。
FONT_TITLE = (FONT_FAMILY, 22, "bold")
FONT_SUBTITLE = (FONT_FAMILY, 12, "normal")
FONT_SECTION = (FONT_FAMILY, 13, "bold")
FONT_BODY = (FONT_FAMILY, 12, "normal")
FONT_SMALL = (FONT_FAMILY, 11, "normal")
FONT_BUTTON = (FONT_FAMILY, 13, "bold")
FONT_MONO = (MONO_FAMILY, 11, "normal")


#: 每種工作狀態對應的顏色與文字。
STATUS_STYLE = {
    "pending": (TEXT_MUTED, "等待中"),
    "probing": (TEXT_SECONDARY, "檢查中"),
    "running": (ACCENT, "轉檔中"),
    "done": (SUCCESS, "完成"),
    "failed": (DANGER, "失敗"),
    "cancelled": (WARNING, "已取消"),
}
