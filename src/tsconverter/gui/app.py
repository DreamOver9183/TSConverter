"""主視窗。

拖放的整合有個已知的坑：``tkinterdnd2`` 需要它自己的 ``Tk`` 子類別才能註冊
DND 事件，而 CustomTkinter 也有自己的 ``CTk``。解法是讓視窗同時繼承兩者，
並在建構後手動呼叫 ``TkdndVersion`` 的初始化。若這一步失敗（缺少 tcl 資源、
被防毒擋掉），介面必須照常運作，只是少了拖放 —— 不能讓整個 app 開不起來。
"""

from __future__ import annotations

import queue
import threading
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from ..config import Settings, default_workers
from ..convert import default_output_dir, find_ts_files, open_in_file_manager
from ..ffmpeg import FFmpegUnavailableError, Toolchain, ensure_toolchain
from ..jobs import BatchRunner, BatchSummary, Task, TaskState, build_tasks, summarize
from . import theme
from .widgets import EmptyState, LogPanel, TaskRow

WINDOW_TITLE = "TSConverter"
#: 預設高度要放得下整個側邊欄，否則選項區一開始就得捲動。
WINDOW_SIZE = (1060, 820)
MIN_SIZE = (900, 640)

#: UI 事件輪詢間隔（毫秒）。
POLL_INTERVAL_MS = 80


def _make_root() -> tuple[ctk.CTk, bool]:
    """建立主視窗，盡量把拖放能力也一起裝上。

    Returns:
        (視窗, 拖放是否可用)
    """
    try:
        from tkinterdnd2 import TkinterDnD

        class DndCTk(ctk.CTk, TkinterDnD.DnDWrapper):
            """同時具備 CustomTkinter 外觀與 tkinterdnd2 拖放能力的視窗。"""

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                # tkinterdnd2 靠這個屬性判斷自己有沒有被初始化過。
                self.TkdndVersion = TkinterDnD._require(self)

        return DndCTk(), True
    except Exception:
        # 缺少 tcl 資源、平台不支援、被防毒擋掉都走這裡。
        return ctk.CTk(), False


class ConverterApp:
    """把介面、設定與轉檔引擎接起來。"""

    def __init__(self) -> None:
        self.settings = Settings.load()
        ctk.set_appearance_mode(self.settings.appearance)
        ctk.set_default_color_theme("blue")

        self.root, self.dnd_available = _make_root()
        self.root.title(WINDOW_TITLE)
        self.root.geometry(f"{WINDOW_SIZE[0]}x{WINDOW_SIZE[1]}")
        self.root.minsize(*MIN_SIZE)
        self.root.configure(fg_color=theme.BG_WINDOW)

        self.toolchain: Toolchain | None = None
        self.sources: list[Path] = []
        self.tasks: list[Task] = []
        self.rows: dict[int, TaskRow] = {}
        self.runner: BatchRunner | None = None
        self.output_dir: Path | None = None

        # 工作執行緒透過這個佇列把事件送回主執行緒；Tk 不是執行緒安全的。
        self.events: queue.Queue = queue.Queue()

        self._build_ui()
        self._install_dnd()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(POLL_INTERVAL_MS, self._drain_events)

    # ------------------------------------------------------------------
    # 版面
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self.root.grid_columnconfigure(0, weight=1)
        self.root.grid_rowconfigure(1, weight=1)

        self._build_header()

        body = ctk.CTkFrame(self.root, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew", padx=theme.SPACE_L)
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=0, minsize=260)
        body.grid_rowconfigure(0, weight=1)

        self._build_queue(body)
        self._build_sidebar(body)
        self._build_footer()

    def _build_header(self) -> None:
        header = ctk.CTkFrame(self.root, fg_color="transparent")
        header.grid(
            row=0, column=0, sticky="ew",
            padx=theme.SPACE_L, pady=(theme.SPACE_L, theme.SPACE_M),
        )
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header,
            text=WINDOW_TITLE,
            font=ctk.CTkFont(*theme.FONT_TITLE),
            text_color=theme.TEXT_PRIMARY,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")

        ctk.CTkLabel(
            header,
            text="行車紀錄器 TS 批次轉檔 · 自動挑選相容的轉檔方式",
            font=ctk.CTkFont(*theme.FONT_SUBTITLE),
            text_color=theme.TEXT_SECONDARY,
            anchor="w",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        self.opt_appearance = ctk.CTkOptionMenu(
            header,
            values=["system", "light", "dark"],
            width=110,
            height=30,
            corner_radius=theme.RADIUS_CONTROL,
            font=ctk.CTkFont(*theme.FONT_SMALL),
            fg_color=theme.NEUTRAL_BUTTON,
            button_color=theme.NEUTRAL_BUTTON,
            button_hover_color=theme.NEUTRAL_BUTTON_HOVER,
            text_color=theme.TEXT_PRIMARY,
            command=self._on_appearance_change,
        )
        self.opt_appearance.set(self.settings.appearance)
        self.opt_appearance.grid(row=0, column=1, rowspan=2, sticky="e")

    def _build_queue(self, parent) -> None:
        panel = ctk.CTkFrame(
            parent,
            corner_radius=theme.RADIUS_CARD,
            fg_color=theme.BG_PANEL,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
        )
        panel.grid(row=0, column=0, sticky="nsew", padx=(0, theme.SPACE_M))
        panel.grid_columnconfigure(0, weight=1)
        panel.grid_rowconfigure(1, weight=1)

        bar = ctk.CTkFrame(panel, fg_color="transparent")
        bar.grid(
            row=0, column=0, sticky="ew",
            padx=theme.SPACE_M, pady=(theme.SPACE_M, theme.SPACE_S),
        )
        bar.grid_columnconfigure(0, weight=1)

        self.lbl_queue = ctk.CTkLabel(
            bar,
            text="檔案佇列",
            font=ctk.CTkFont(*theme.FONT_SECTION),
            text_color=theme.TEXT_PRIMARY,
            anchor="w",
        )
        self.lbl_queue.grid(row=0, column=0, sticky="w")

        self.btn_clear = ctk.CTkButton(
            bar,
            text="清空",
            width=60,
            height=28,
            corner_radius=theme.RADIUS_CONTROL,
            fg_color="transparent",
            hover_color=theme.NEUTRAL_BUTTON_HOVER,
            text_color=theme.TEXT_SECONDARY,
            font=ctk.CTkFont(*theme.FONT_SMALL),
            command=self._clear_sources,
        )
        self.btn_clear.grid(row=0, column=1, sticky="e")

        self.queue_frame = ctk.CTkScrollableFrame(panel, fg_color="transparent")
        self.queue_frame.grid(
            row=1, column=0, sticky="nsew",
            padx=theme.SPACE_S, pady=(0, theme.SPACE_M),
        )
        self.queue_frame.grid_columnconfigure(0, weight=1)

        self.empty_state = EmptyState(self.queue_frame, self.dnd_available)
        self.empty_state.grid(row=0, column=0, sticky="ew")

    def _build_sidebar(self, parent) -> None:
        """側邊欄：上半可捲動的選項，下半固定的動作按鈕。

        動作按鈕必須釘在底部。視窗一縮小，若整欄一起被裁切，「開始轉檔」
        就會消失在畫面外 —— 那是最不能被裁掉的東西。
        """
        shell = ctk.CTkFrame(
            parent,
            corner_radius=theme.RADIUS_CARD,
            fg_color=theme.BG_PANEL,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
        )
        shell.grid(row=0, column=1, sticky="nsew")
        shell.grid_columnconfigure(0, weight=1)
        shell.grid_rowconfigure(0, weight=1)  # 選項區吸收多餘空間
        shell.grid_rowconfigure(1, weight=0)  # 動作區維持原高

        side = ctk.CTkScrollableFrame(shell, fg_color="transparent")
        side.grid(row=0, column=0, sticky="nsew")
        side.grid_columnconfigure(0, weight=1)

        actions = ctk.CTkFrame(shell, fg_color="transparent")
        actions.grid(row=1, column=0, sticky="ew")
        actions.grid_columnconfigure(0, weight=1)

        pad = {"padx": theme.SPACE_M, "sticky": "ew"}
        row = 0

        ctk.CTkButton(
            side,
            text="加入檔案",
            height=38,
            corner_radius=theme.RADIUS_CONTROL,
            fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_HOVER,
            font=ctk.CTkFont(*theme.FONT_BUTTON),
            command=self._pick_files,
        ).grid(row=row, column=0, pady=(theme.SPACE_M, theme.SPACE_S), **pad)
        row += 1

        ctk.CTkButton(
            side,
            text="加入資料夾",
            height=38,
            corner_radius=theme.RADIUS_CONTROL,
            fg_color=theme.NEUTRAL_BUTTON,
            hover_color=theme.NEUTRAL_BUTTON_HOVER,
            text_color=theme.TEXT_PRIMARY,
            font=ctk.CTkFont(*theme.FONT_BUTTON),
            command=self._pick_folder,
        ).grid(row=row, column=0, pady=(0, theme.SPACE_M), **pad)
        row += 1

        ctk.CTkFrame(side, height=1, fg_color=theme.BORDER_SUBTLE).grid(
            row=row, column=0, pady=theme.SPACE_XS, **pad
        )
        row += 1

        ctk.CTkLabel(
            side,
            text="選項",
            font=ctk.CTkFont(*theme.FONT_SECTION),
            text_color=theme.TEXT_PRIMARY,
            anchor="w",
        ).grid(row=row, column=0, pady=(theme.SPACE_S, theme.SPACE_XS), **pad)
        row += 1

        self.var_recursive = ctk.BooleanVar(value=self.settings.recursive)
        self.var_merge = ctk.BooleanVar(value=self.settings.merge_segments)
        self.var_lossless = ctk.BooleanVar(value=self.settings.lossless_only)

        for var, text, tip in [
            (self.var_recursive, "含子資料夾", None),
            (self.var_merge, "合併連續片段", "把同一趟行程的片段接成單一 MP4"),
            (self.var_lossless, "僅無損轉檔", "不重新編碼畫面，不相容的檔案會失敗"),
        ]:
            ctk.CTkCheckBox(
                side,
                text=text,
                variable=var,
                font=ctk.CTkFont(*theme.FONT_BODY),
                text_color=theme.TEXT_PRIMARY,
                checkbox_width=18,
                checkbox_height=18,
                corner_radius=5,
                fg_color=theme.ACCENT,
                hover_color=theme.ACCENT_HOVER,
                command=self._persist_settings,
            ).grid(row=row, column=0, pady=(theme.SPACE_XS, 0), **pad)
            row += 1
            if tip:
                ctk.CTkLabel(
                    side,
                    text=tip,
                    font=ctk.CTkFont(*theme.FONT_SMALL),
                    text_color=theme.TEXT_MUTED,
                    anchor="w",
                    wraplength=210,
                    justify="left",
                ).grid(row=row, column=0, padx=(theme.SPACE_M + 26, theme.SPACE_M), sticky="ew")
                row += 1

        # 標籤與下拉並排，省下一整行的高度。
        workers_row = ctk.CTkFrame(side, fg_color="transparent")
        workers_row.grid(row=row, column=0, pady=(theme.SPACE_M, theme.SPACE_M), **pad)
        workers_row.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            workers_row,
            text="同時轉檔數",
            font=ctk.CTkFont(*theme.FONT_BODY),
            text_color=theme.TEXT_PRIMARY,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")

        self.opt_workers = ctk.CTkOptionMenu(
            workers_row,
            values=[str(n) for n in range(1, 9)],
            width=76,
            height=30,
            corner_radius=theme.RADIUS_CONTROL,
            font=ctk.CTkFont(*theme.FONT_BODY),
            fg_color=theme.NEUTRAL_BUTTON,
            button_color=theme.NEUTRAL_BUTTON,
            button_hover_color=theme.NEUTRAL_BUTTON_HOVER,
            text_color=theme.TEXT_PRIMARY,
            command=lambda _v: self._persist_settings(),
        )
        self.opt_workers.set(str(self.settings.workers or default_workers()))
        self.opt_workers.grid(row=0, column=1, sticky="e")

        # --- 以下固定在側邊欄底部，永遠不會被裁切 ---
        row = 0
        ctk.CTkFrame(actions, height=1, fg_color=theme.BORDER_SUBTLE).grid(
            row=row, column=0, pady=(0, theme.SPACE_M), **pad
        )
        row += 1

        self.btn_run = ctk.CTkButton(
            actions,
            text="開始轉檔",
            height=44,
            corner_radius=theme.RADIUS_CONTROL,
            fg_color=theme.SUCCESS,
            hover_color=theme.SUCCESS_HOVER,
            font=ctk.CTkFont(*theme.FONT_BUTTON),
            command=self._start,
        )
        self.btn_run.grid(row=row, column=0, pady=(0, theme.SPACE_S), **pad)
        row += 1

        self.btn_cancel = ctk.CTkButton(
            actions,
            text="停止",
            height=34,
            corner_radius=theme.RADIUS_CONTROL,
            fg_color=theme.DANGER,
            hover_color=theme.DANGER_HOVER,
            font=ctk.CTkFont(*theme.FONT_BUTTON),
            state="disabled",
            command=self._cancel,
        )
        self.btn_cancel.grid(row=row, column=0, pady=(0, theme.SPACE_S), **pad)
        row += 1

        self.btn_open = ctk.CTkButton(
            actions,
            text="開啟輸出資料夾",
            height=34,
            corner_radius=theme.RADIUS_CONTROL,
            fg_color="transparent",
            hover_color=theme.NEUTRAL_BUTTON_HOVER,
            text_color=theme.TEXT_SECONDARY,
            font=ctk.CTkFont(*theme.FONT_BODY),
            state="disabled",
            command=self._open_output,
        )
        self.btn_open.grid(row=row, column=0, pady=(0, theme.SPACE_M), **pad)

    def _build_footer(self) -> None:
        footer = ctk.CTkFrame(self.root, fg_color="transparent")
        footer.grid(
            row=2, column=0, sticky="ew",
            padx=theme.SPACE_L, pady=(theme.SPACE_M, theme.SPACE_L),
        )
        footer.grid_columnconfigure(0, weight=1)

        bar = ctk.CTkFrame(footer, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew")
        bar.grid_columnconfigure(0, weight=1)

        self.overall = ctk.CTkProgressBar(
            bar,
            height=8,
            corner_radius=theme.RADIUS_PILL,
            progress_color=theme.ACCENT,
            fg_color=theme.BG_INSET,
        )
        self.overall.set(0)
        self.overall.grid(row=0, column=0, sticky="ew")

        self.lbl_overall = ctk.CTkLabel(
            bar,
            text="尚未開始",
            font=ctk.CTkFont(*theme.FONT_SMALL),
            text_color=theme.TEXT_SECONDARY,
            width=170,
            anchor="e",
        )
        self.lbl_overall.grid(row=0, column=1, sticky="e", padx=(theme.SPACE_M, 0))

        self.log_panel = LogPanel(footer)
        self.log_panel.grid(row=1, column=0, sticky="ew", pady=(theme.SPACE_S, 0))

    # ------------------------------------------------------------------
    # 拖放
    # ------------------------------------------------------------------
    def _install_dnd(self) -> None:
        if not self.dnd_available:
            self.log("提示：這個環境無法使用拖放，請改用「加入檔案」按鈕。")
            return
        try:
            from tkinterdnd2 import DND_FILES

            self.root.drop_target_register(DND_FILES)
            self.root.dnd_bind("<<Drop>>", self._on_drop)
        except Exception as exc:
            self.dnd_available = False
            self.log(f"提示：拖放功能無法啟用（{exc}），請改用按鈕加入檔案。")

    def _on_drop(self, event) -> None:
        paths = self._parse_drop(event.data)
        self._add_paths(paths)

    @staticmethod
    def _parse_drop(data: str) -> list[Path]:
        """解析 tkdnd 傳來的路徑字串。

        含空白的路徑會被大括號包起來，例如
        ``{C:/My Videos/a.ts} C:/b.ts``，所以不能直接 split。
        """
        paths: list[Path] = []
        token = ""
        in_brace = False

        for char in data:
            if char == "{":
                in_brace = True
            elif char == "}":
                in_brace = False
                if token:
                    paths.append(Path(token))
                    token = ""
            elif char == " " and not in_brace:
                if token:
                    paths.append(Path(token))
                    token = ""
            else:
                token += char

        if token:
            paths.append(Path(token))
        return paths

    # ------------------------------------------------------------------
    # 來源管理
    # ------------------------------------------------------------------
    def _pick_files(self) -> None:
        selected = filedialog.askopenfilenames(
            title="選擇 TS 檔案",
            filetypes=[("MPEG-TS 影片", "*.ts"), ("所有檔案", "*.*")],
        )
        self._add_paths([Path(p) for p in selected])

    def _pick_folder(self) -> None:
        folder = filedialog.askdirectory(title="選擇包含 TS 檔案的資料夾")
        if folder:
            self._add_paths([Path(folder)])

    def _add_paths(self, paths: list[Path]) -> None:
        recursive = self.var_recursive.get()
        found: list[Path] = []
        for path in paths:
            if path.exists():
                found.extend(find_ts_files(path, recursive=recursive))

        existing = {p.resolve() for p in self.sources}
        added = 0
        for path in found:
            if path.resolve() not in existing:
                self.sources.append(path)
                existing.add(path.resolve())
                added += 1

        if added:
            self.log(f"加入 {added} 個 TS 檔案。")
        elif paths:
            self.log("沒有找到新的 TS 檔案（可能已在清單中，或資料夾裡沒有 .ts）。")

        self._rebuild_queue()

    def _clear_sources(self) -> None:
        if self.runner is not None and not self._finished:
            return
        self.sources.clear()
        self.tasks.clear()
        self._rebuild_queue()

    def _remove_task(self, task: Task) -> None:
        for source in task.sources:
            self.sources = [p for p in self.sources if p != source]
        self._rebuild_queue()

    def _rebuild_queue(self) -> None:
        """依目前的來源清單重畫佇列。"""
        for row in self.rows.values():
            row.destroy()
        self.rows.clear()
        self.empty_state.grid_forget()

        if not self.sources:
            self.empty_state.grid(row=0, column=0, sticky="ew")
            self.lbl_queue.configure(text="檔案佇列")
            self._set_overall(0, "尚未開始")
            return

        self.lbl_queue.configure(text=f"檔案佇列（{len(self.sources)}）")

        # 還沒開始轉檔時先用一對一的 placeholder，實際分組要等探測完才知道。
        tasks = self.tasks or [
            Task(sources=[path], destination=Path(path.stem + ".mp4"))
            for path in self.sources
        ]

        for index, task in enumerate(tasks):
            row = TaskRow(self.queue_frame, task, on_remove=self._remove_task)
            row.grid(
                row=index, column=0, sticky="ew",
                pady=(0, theme.SPACE_S), padx=theme.SPACE_XS,
            )
            row.refresh()
            self.rows[id(task)] = row

    # ------------------------------------------------------------------
    # 轉檔流程
    # ------------------------------------------------------------------
    @property
    def _finished(self) -> bool:
        return self.runner is None or all(
            t.state in (TaskState.DONE, TaskState.FAILED, TaskState.CANCELLED)
            for t in self.tasks
        )

    def _start(self) -> None:
        if not self.sources:
            messagebox.showinfo("還沒有檔案", "請先加入要轉檔的 TS 檔案或資料夾。")
            return

        self._persist_settings()
        self._set_running(True)
        self.log("正在準備轉檔環境…")

        threading.Thread(target=self._prepare_and_run, daemon=True).start()

    def _prepare_and_run(self) -> None:
        """在背景準備工具鏈、探測檔案，然後開跑。"""
        try:
            self.toolchain = ensure_toolchain(self.emit_log)
        except FFmpegUnavailableError as exc:
            self.events.put(("error", str(exc)))
            return

        self.output_dir = default_output_dir(self.sources)

        try:
            tasks = build_tasks(
                self.toolchain,
                self.sources,
                self.output_dir,
                merge_segments=self.var_merge.get(),
                on_log=self.emit_log,
            )
        except Exception as exc:
            self.events.put(("error", f"準備工作清單時發生錯誤：{exc}"))
            return

        self.events.put(("tasks", tasks))

        self.runner = BatchRunner(
            self.toolchain,
            tasks,
            workers=int(self.opt_workers.get()),
            lossless_only=self.var_lossless.get(),
            on_task_update=lambda task: self.events.put(("task", task)),
            on_log=self.emit_log,
            on_done=lambda summary: self.events.put(("done", summary)),
        )
        self.runner.run()

    def _cancel(self) -> None:
        if self.runner is not None:
            self.runner.cancel()
            self.log("正在停止…（進行中的檔案會被中止）")
            self.btn_cancel.configure(state="disabled")

    def _set_running(self, running: bool) -> None:
        self.btn_run.configure(state="disabled" if running else "normal")
        self.btn_cancel.configure(state="normal" if running else "disabled")
        self.btn_clear.configure(state="disabled" if running else "normal")

    def _open_output(self) -> None:
        if self.output_dir is not None and self.output_dir.exists():
            open_in_file_manager(self.output_dir)

    # ------------------------------------------------------------------
    # 執行緒 → 主執行緒
    # ------------------------------------------------------------------
    def emit_log(self, message: str) -> None:
        self.events.put(("log", message))

    def log(self, message: str) -> None:
        self.log_panel.append(message)

    def _drain_events(self) -> None:
        """把工作執行緒送來的事件套用到畫面上。

        Tk 只能在主執行緒操作，所以所有更新都得經過這裡。
        """
        try:
            while True:
                kind, payload = self.events.get_nowait()

                if kind == "log":
                    self.log(payload)
                elif kind == "tasks":
                    self.tasks = payload
                    self._rebuild_queue()
                elif kind == "task":
                    self._update_task_row(payload)
                elif kind == "done":
                    self._on_batch_done(payload)
                elif kind == "error":
                    self._set_running(False)
                    self.log(f"錯誤：{payload}")
                    messagebox.showerror("無法開始轉檔", payload)
        except queue.Empty:
            pass

        self.root.after(POLL_INTERVAL_MS, self._drain_events)

    def _update_task_row(self, task: Task) -> None:
        row = self.rows.get(id(task))
        if row is not None:
            row.refresh()
        self._refresh_overall()

    def _refresh_overall(self) -> None:
        if not self.tasks:
            return
        total = len(self.tasks)
        completed = sum(
            1
            for t in self.tasks
            if t.state in (TaskState.DONE, TaskState.FAILED, TaskState.CANCELLED)
        )
        fraction = sum(
            1.0 if t.state is not TaskState.RUNNING else t.progress
            for t in self.tasks
            if t.state in (TaskState.DONE, TaskState.FAILED, TaskState.CANCELLED, TaskState.RUNNING)
        )
        self._set_overall(fraction / total, f"{completed} / {total} 完成")

    def _set_overall(self, fraction: float, label: str) -> None:
        self.overall.set(max(0.0, min(fraction, 1.0)))
        self.lbl_overall.configure(text=label)

    def _on_batch_done(self, summary: BatchSummary) -> None:
        self._set_running(False)
        self.btn_open.configure(state="normal")
        message = summarize(summary)
        self.log(message)
        self._set_overall(1.0, f"{summary.total} / {summary.total} 完成")

        if summary.failed:
            messagebox.showwarning("轉檔結束", f"{message}\n\n失敗的項目在清單中會顯示原因。")
        elif summary.cancelled:
            messagebox.showinfo("已停止", message)
        else:
            messagebox.showinfo("轉檔完成", message)

    # ------------------------------------------------------------------
    # 設定
    # ------------------------------------------------------------------
    def _on_appearance_change(self, value: str) -> None:
        ctk.set_appearance_mode(value)
        self._persist_settings()

    def _persist_settings(self) -> None:
        self.settings.recursive = self.var_recursive.get()
        self.settings.merge_segments = self.var_merge.get()
        self.settings.lossless_only = self.var_lossless.get()
        self.settings.appearance = self.opt_appearance.get()
        try:
            self.settings.workers = int(self.opt_workers.get())
        except ValueError:
            self.settings.workers = default_workers()
        self.settings.save()

    def _on_close(self) -> None:
        if self.runner is not None and not self._finished:
            if not messagebox.askokcancel("還在轉檔中", "轉檔尚未完成，確定要關閉嗎？"):
                return
            self.runner.cancel()
        self._persist_settings()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main() -> int:
    ConverterApp().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
