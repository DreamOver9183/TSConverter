"""可重複使用的介面元件。"""

from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from ..jobs import Task, TaskState
from . import theme


def _format_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit in ("B", "KB") else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


class TaskRow(ctk.CTkFrame):
    """佇列裡的一列：檔名、狀態、進度條，失敗時可展開看原因。

    「用了哪一段轉檔方式」會直接顯示在這裡，使用者才知道哪些檔案是無損
    直接封裝、哪些被重新編碼過（也就是有畫質損失）。
    """

    def __init__(self, master, task: Task, on_remove: Callable[[Task], None] | None = None):
        super().__init__(
            master,
            corner_radius=theme.RADIUS_CARD,
            fg_color=theme.BG_CARD,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
        )
        self.task = task
        self._on_remove = on_remove
        self._expanded = False

        self.grid_columnconfigure(0, weight=1)

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=theme.SPACE_M, pady=(theme.SPACE_M, 0))
        top.grid_columnconfigure(0, weight=1)

        self.lbl_name = ctk.CTkLabel(
            top,
            text=task.title,
            font=ctk.CTkFont(*theme.FONT_SECTION),
            text_color=theme.TEXT_PRIMARY,
            anchor="w",
        )
        self.lbl_name.grid(row=0, column=0, sticky="w")

        self.lbl_status = ctk.CTkLabel(
            top,
            text="等待中",
            font=ctk.CTkFont(*theme.FONT_SMALL),
            text_color=theme.TEXT_MUTED,
            anchor="e",
        )
        self.lbl_status.grid(row=0, column=1, sticky="e", padx=(theme.SPACE_S, 0))

        self.btn_remove = ctk.CTkButton(
            top,
            text="✕",
            width=24,
            height=24,
            corner_radius=theme.RADIUS_CONTROL,
            fg_color="transparent",
            hover_color=theme.NEUTRAL_BUTTON_HOVER,
            text_color=theme.TEXT_MUTED,
            font=ctk.CTkFont(*theme.FONT_SMALL),
            command=self._remove,
        )
        self.btn_remove.grid(row=0, column=2, sticky="e", padx=(theme.SPACE_XS, 0))

        self.progress = ctk.CTkProgressBar(
            self,
            height=6,
            corner_radius=theme.RADIUS_PILL,
            progress_color=theme.ACCENT,
            fg_color=theme.BG_INSET,
        )
        self.progress.set(0)
        self.progress.grid(
            row=1, column=0, sticky="ew", padx=theme.SPACE_M, pady=(theme.SPACE_S, 0)
        )

        self.lbl_detail = ctk.CTkLabel(
            self,
            text=self._source_summary(),
            font=ctk.CTkFont(*theme.FONT_SMALL),
            text_color=theme.TEXT_SECONDARY,
            anchor="w",
            justify="left",
        )
        self.lbl_detail.grid(
            row=2, column=0, sticky="ew", padx=theme.SPACE_M, pady=(theme.SPACE_XS, theme.SPACE_M)
        )

        # 失敗時才會出現的原始記錄，預設收起來。
        self.txt_error: ctk.CTkTextbox | None = None

    def _source_summary(self) -> str:
        try:
            total = sum(p.stat().st_size for p in self.task.sources)
        except OSError:
            return ""
        info = self.task.info
        codec = ""
        if info is not None and (info.video_codec or info.audio_codec):
            codec = f" · {info.video_codec or '無視訊'}/{info.audio_codec or '無音訊'}"
        return f"{_format_size(total)}{codec}"

    def _remove(self) -> None:
        if self._on_remove is not None:
            self._on_remove(self.task)

    def refresh(self) -> None:
        """依 task 目前狀態更新畫面。"""
        task = self.task
        color, label = theme.STATUS_STYLE[task.state.value]

        self.progress.set(task.progress)
        self.btn_remove.configure(
            state="disabled" if task.state is TaskState.RUNNING else "normal"
        )

        if task.state is TaskState.RUNNING:
            self.lbl_status.configure(text=f"{label} {task.progress * 100:.0f}%", text_color=color)
            self.progress.configure(progress_color=theme.ACCENT)
        elif task.state is TaskState.DONE:
            tier = task.tier_used
            suffix = f"（{tier.label}）" if tier else ""
            self.lbl_status.configure(text=f"{label}{suffix}", text_color=color)
            # 有畫質損失的用警示色，讓使用者一眼看出哪些被重新編碼過。
            reencoded = task.result is not None and task.result.was_reencoded
            self.progress.configure(
                progress_color=theme.WARNING if reencoded else theme.SUCCESS
            )
        elif task.state is TaskState.FAILED:
            self.lbl_status.configure(text=label, text_color=color)
            self.progress.configure(progress_color=theme.DANGER)
            self._show_error()
        else:
            self.lbl_status.configure(text=label, text_color=color)

        detail = self._source_summary()
        if task.state is TaskState.FAILED and task.result and task.result.error:
            detail = task.result.error
        elif task.state is TaskState.DONE and task.result and task.result.was_reencoded:
            detail = f"{detail} · 畫面已重新編碼以確保相容性"
        self.lbl_detail.configure(text=detail)

    def _show_error(self) -> None:
        """失敗時把 FFmpeg 的原始輸出附在下面，讓使用者能直接複製回報。"""
        result = self.task.result
        if result is None or not result.error_detail or self.txt_error is not None:
            return

        self.txt_error = ctk.CTkTextbox(
            self,
            height=110,
            corner_radius=theme.RADIUS_CONTROL,
            fg_color=theme.BG_INSET,
            text_color=theme.TEXT_SECONDARY,
            font=ctk.CTkFont(*theme.FONT_MONO),
            wrap="none",
        )
        self.txt_error.insert("1.0", result.error_detail)
        self.txt_error.configure(state="disabled")
        self.txt_error.grid(
            row=3, column=0, sticky="ew", padx=theme.SPACE_M, pady=(0, theme.SPACE_M)
        )


class LogPanel(ctk.CTkFrame):
    """可摺疊的工作日誌。"""

    def __init__(self, master):
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self._open = False

        self.btn_toggle = ctk.CTkButton(
            self,
            text="▸  工作日誌",
            anchor="w",
            height=30,
            corner_radius=theme.RADIUS_CONTROL,
            fg_color="transparent",
            hover_color=theme.NEUTRAL_BUTTON_HOVER,
            text_color=theme.TEXT_SECONDARY,
            font=ctk.CTkFont(*theme.FONT_BODY),
            command=self.toggle,
        )
        self.btn_toggle.grid(row=0, column=0, sticky="ew")

        self.textbox = ctk.CTkTextbox(
            self,
            height=120,
            corner_radius=theme.RADIUS_CONTROL,
            fg_color=theme.BG_INSET,
            text_color=theme.TEXT_SECONDARY,
            font=ctk.CTkFont(*theme.FONT_MONO),
        )
        self.textbox.configure(state="disabled")

    def toggle(self) -> None:
        self._open = not self._open
        if self._open:
            self.btn_toggle.configure(text="▾  工作日誌")
            self.textbox.grid(row=1, column=0, sticky="ew", pady=(theme.SPACE_S, 0))
        else:
            self.btn_toggle.configure(text="▸  工作日誌")
            self.textbox.grid_forget()

    def append(self, message: str) -> None:
        self.textbox.configure(state="normal")
        self.textbox.insert("end", message + "\n")
        self.textbox.see("end")
        self.textbox.configure(state="disabled")

    def dump(self) -> str:
        return self.textbox.get("1.0", "end").strip()


class EmptyState(ctk.CTkFrame):
    """佇列空的時候顯示的引導畫面。"""

    def __init__(self, master, dnd_available: bool):
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)

        hint = (
            "把 TS 檔案或整個資料夾拖進來"
            if dnd_available
            else "用上方按鈕加入 TS 檔案或資料夾"
        )

        ctk.CTkLabel(
            self,
            text="🎬",
            font=ctk.CTkFont(size=44),
            text_color=theme.TEXT_MUTED,
        ).grid(row=0, column=0, pady=(theme.SPACE_XL, theme.SPACE_S))

        ctk.CTkLabel(
            self,
            text=hint,
            font=ctk.CTkFont(*theme.FONT_SECTION),
            text_color=theme.TEXT_SECONDARY,
        ).grid(row=1, column=0)

        ctk.CTkLabel(
            self,
            text="轉檔會自動挑選相容的方式，遇到問題會告訴你原因",
            font=ctk.CTkFont(*theme.FONT_SMALL),
            text_color=theme.TEXT_MUTED,
        ).grid(row=2, column=0, pady=(theme.SPACE_XS, theme.SPACE_XL))
