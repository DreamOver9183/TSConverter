import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import urllib.request
import zipfile
from tkinter import filedialog, messagebox, ttk


CREATE_NO_WINDOW = 0x08000000
FFMPEG_DOWNLOAD_URL = "https://github.com/BtbN/FFmpeg-Builds/releases/latest/download/ffmpeg-master-latest-win64-gpl.zip"


class VideoConverter:
    def __init__(self, root):
        self.root = root
        self.root.title("TS 快速轉檔器")
        self.root.geometry("780x540")
        self.root.minsize(700, 500)
        self.root.configure(bg="#0b0f14")

        self.source_folder = tk.StringVar()
        self.ts_files = []
        self.event_queue = queue.Queue()
        self.ffmpeg_cmd = None

        self.setup_style()
        self.build_layout()
        self.root.after(100, self.process_ui_events)

    def setup_style(self):
        self.colors = {
            "bg": "#0b0f14",
            "card": "#111821",
            "card_alt": "#17212c",
            "text_main": "#e6edf3",
            "text_sub": "#9aa7b6",
            "accent": "#2f81f7",
            "success": "#2ea043"
        }

        self.font_title = ("Segoe UI Semibold", 20)
        self.font_subtitle = ("Segoe UI", 10)
        self.font_label = ("Segoe UI Semibold", 10)
        self.font_ui = ("Segoe UI", 10)
        self.font_button = ("Segoe UI Semibold", 10)

        self.style = ttk.Style()
        self.style.theme_use("clam")
        self.style.configure(
            "Modern.Horizontal.TProgressbar",
            troughcolor="#0f1620",
            background=self.colors["accent"],
            bordercolor="#0f1620",
            lightcolor=self.colors["accent"],
            darkcolor=self.colors["accent"],
            thickness=12,
        )

    def build_layout(self):
        container = tk.Frame(self.root, bg=self.colors["bg"])
        container.pack(fill="both", expand=True, padx=24, pady=20)

        header = tk.Frame(container, bg=self.colors["bg"])
        header.pack(fill="x")
        tk.Label(
            header,
            text="TS -> MP4 轉檔中心",
            bg=self.colors["bg"],
            fg=self.colors["text_main"],
            font=self.font_title,
        ).pack(anchor="w")
        tk.Label(
            header,
            text="暗色介面 + 一次打包，使用者下載後雙擊即可開始",
            bg=self.colors["bg"],
            fg=self.colors["text_sub"],
            font=self.font_subtitle,
        ).pack(anchor="w", pady=(4, 0))

        folder_card = tk.Frame(
            container,
            bg=self.colors["card"],
            bd=0,
            highlightthickness=1,
            highlightbackground="#1f2a36",
        )
        folder_card.pack(fill="x", pady=(16, 10))
        folder_inner = tk.Frame(folder_card, bg=self.colors["card"])
        folder_inner.pack(fill="x", padx=14, pady=14)

        tk.Label(
            folder_inner,
            text="來源資料夾",
            bg=self.colors["card"],
            fg=self.colors["text_main"],
            font=self.font_label,
        ).grid(row=0, column=0, sticky="w")

        self.lbl_count = tk.Label(
            folder_inner,
            text="尚未載入檔案",
            bg=self.colors["card"],
            fg=self.colors["text_sub"],
            font=self.font_subtitle,
        )
        self.lbl_count.grid(row=0, column=1, sticky="e")

        self.entry_path = tk.Entry(
            folder_inner,
            textvariable=self.source_folder,
            font=self.font_ui,
            relief="flat",
            bd=0,
            bg="#0f1620",
            fg=self.colors["text_main"],
            insertbackground=self.colors["text_main"],
            disabledbackground="#0f1620",
            disabledforeground=self.colors["text_sub"],
        )
        self.entry_path.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 12), ipady=8)
        self.entry_path.configure(state="readonly")

        self.btn_pick = tk.Button(
            folder_inner,
            text="選取資料夾",
            command=self.load_folder,
            relief="flat",
            bd=0,
            cursor="hand2",
            bg=self.colors["accent"],
            fg="white",
            activebackground="#1f6fe5",
            activeforeground="white",
            font=self.font_button,
            padx=16,
            pady=8,
        )
        self.btn_pick.grid(row=2, column=0, sticky="w")

        self.btn_run = tk.Button(
            folder_inner,
            text="開始轉檔",
            command=self.start_thread,
            relief="flat",
            bd=0,
            cursor="hand2",
            bg=self.colors["success"],
            fg="white",
            activebackground="#278d3c",
            activeforeground="white",
            font=self.font_button,
            padx=18,
            pady=8,
        )
        self.btn_run.grid(row=2, column=1, sticky="e")

        folder_inner.columnconfigure(0, weight=1)
        folder_inner.columnconfigure(1, weight=1)

        progress_card = tk.Frame(
            container,
            bg=self.colors["card_alt"],
            bd=0,
            highlightthickness=1,
            highlightbackground="#223041",
        )
        progress_card.pack(fill="x", pady=(0, 10))
        progress_inner = tk.Frame(progress_card, bg=self.colors["card_alt"])
        progress_inner.pack(fill="x", padx=14, pady=12)

        self.lbl_progress = tk.Label(
            progress_inner,
            text="進度：0 / 0",
            bg=self.colors["card_alt"],
            fg=self.colors["text_main"],
            font=self.font_subtitle,
        )
        self.lbl_progress.pack(anchor="w", pady=(0, 8))

        self.progress = ttk.Progressbar(
            progress_inner,
            orient="horizontal",
            mode="determinate",
            style="Modern.Horizontal.TProgressbar",
        )
        self.progress.pack(fill="x")

        log_card = tk.Frame(
            container,
            bg=self.colors["card"],
            bd=0,
            highlightthickness=1,
            highlightbackground="#1f2a36",
        )
        log_card.pack(fill="both", expand=True)
        log_inner = tk.Frame(log_card, bg=self.colors["card"])
        log_inner.pack(fill="both", expand=True, padx=14, pady=12)

        tk.Label(
            log_inner,
            text="工作日誌",
            bg=self.colors["card"],
            fg=self.colors["text_main"],
            font=self.font_label,
        ).pack(anchor="w", pady=(0, 8))

        self.txt_log = tk.Text(
            log_inner,
            height=12,
            state="disabled",
            relief="flat",
            bd=0,
            bg="#0f1620",
            fg=self.colors["text_main"],
            font=("Cascadia Code", 10),
            insertbackground=self.colors["text_main"],
            padx=10,
            pady=10,
        )
        self.txt_log.pack(fill="both", expand=True)

    def log(self, text):
        self.txt_log.config(state="normal")
        self.txt_log.insert("end", text + "\n")
        self.txt_log.see("end")
        self.txt_log.config(state="disabled")

    def set_controls_running(self, running):
        run_state = "disabled" if running else "normal"
        self.btn_run.config(state=run_state)
        self.btn_pick.config(state=run_state)

    def process_ui_events(self):
        try:
            while True:
                event_name, payload = self.event_queue.get_nowait()
                if event_name == "log":
                    self.log(payload)
                elif event_name == "progress":
                    self.progress["value"] = payload
                    max_value = int(self.progress["maximum"])
                    self.lbl_progress.config(text=f"進度：{int(payload)} / {max_value}")
                elif event_name == "done":
                    self.set_controls_running(False)
                    messagebox.showinfo("完成", payload)
                elif event_name == "error":
                    self.set_controls_running(False)
                    messagebox.showerror("錯誤", payload)
        except queue.Empty:
            pass

        self.root.after(100, self.process_ui_events)

    def emit_log(self, text):
        self.event_queue.put(("log", text))

    def emit_progress(self, value):
        self.event_queue.put(("progress", value))

    def emit_done(self, text):
        self.event_queue.put(("done", text))

    def emit_error(self, text):
        self.event_queue.put(("error", text))

    def app_base_dir(self):
        if getattr(sys, "frozen", False):
            return os.path.dirname(sys.executable)
        return os.path.dirname(os.path.abspath(__file__))

    def local_ffmpeg_cache_dir(self):
        local_app_data = os.getenv("LOCALAPPDATA")
        if local_app_data:
            return os.path.join(local_app_data, "TSConverter")
        return self.app_base_dir()

    def resolve_ffmpeg(self):
        candidates = [
            os.path.join(self.app_base_dir(), "ffmpeg.exe"),
            os.path.join(self.local_ffmpeg_cache_dir(), "ffmpeg.exe"),
        ]

        for item in candidates:
            if os.path.isfile(item):
                return item

        ffmpeg_in_path = shutil.which("ffmpeg")
        if ffmpeg_in_path:
            return ffmpeg_in_path

        return None

    def download_ffmpeg(self):
        cache_dir = self.local_ffmpeg_cache_dir()
        os.makedirs(cache_dir, exist_ok=True)
        target_ffmpeg = os.path.join(cache_dir, "ffmpeg.exe")

        if os.path.isfile(target_ffmpeg):
            return target_ffmpeg

        zip_path = os.path.join(tempfile.gettempdir(), "tsconverter_ffmpeg.zip")
        self.emit_log("未偵測到 FFmpeg，開始自動下載（首次啟動只需一次）。")

        try:
            with urllib.request.urlopen(FFMPEG_DOWNLOAD_URL, timeout=120) as response:
                total_size = int(response.headers.get("Content-Length", 0))
                downloaded = 0
                chunk_size = 1024 * 1024
                next_report = 10

                with open(zip_path, "wb") as output_file:
                    while True:
                        chunk = response.read(chunk_size)
                        if not chunk:
                            break
                        output_file.write(chunk)
                        downloaded += len(chunk)

                        if total_size > 0:
                            percent = int(downloaded * 100 / total_size)
                            if percent >= next_report:
                                self.emit_log(f"FFmpeg 下載進度：{percent}%")
                                next_report += 10

            with zipfile.ZipFile(zip_path, "r") as zip_file:
                ffmpeg_member = None
                for name in zip_file.namelist():
                    normalized = name.replace("\\", "/").lower()
                    if normalized.endswith("/bin/ffmpeg.exe"):
                        ffmpeg_member = name
                        break

                if not ffmpeg_member:
                    raise RuntimeError("下載內容中找不到 ffmpeg.exe")

                with zip_file.open(ffmpeg_member) as source, open(target_ffmpeg, "wb") as target:
                    shutil.copyfileobj(source, target)

            self.emit_log("FFmpeg 已下載並準備完成。")
            return target_ffmpeg

        finally:
            if os.path.isfile(zip_path):
                try:
                    os.remove(zip_path)
                except OSError:
                    pass

    def ensure_ffmpeg_ready(self):
        self.ffmpeg_cmd = self.resolve_ffmpeg()
        if self.ffmpeg_cmd:
            self.emit_log(f"使用 FFmpeg: {self.ffmpeg_cmd}")
            return True

        try:
            self.ffmpeg_cmd = self.download_ffmpeg()
            return True
        except Exception as exc:
            self.emit_log(f"FFmpeg 自動準備失敗: {exc}")
            return False

    def load_folder(self):
        path = filedialog.askdirectory()
        if path:
            try:
                self.source_folder.set(path)
                self.ts_files = sorted(
                    [name for name in os.listdir(path) if name.lower().endswith(".ts")]
                )
                self.lbl_count.config(text=f"共找到 {len(self.ts_files)} 個 TS 檔")
                self.log(f"成功載入資料夾。找到 {len(self.ts_files)} 個 TS 檔案。")
            except Exception as exc:
                self.lbl_count.config(text="載入失敗")
                self.log(f"-> 載入資料夾失敗: {exc}")

    def start_thread(self):
        if not self.ts_files:
            messagebox.showwarning("提示", "請先選擇包含 TS 檔案的資料夾！")
            return

        self.set_controls_running(True)
        self.progress["value"] = 0
        self.progress["maximum"] = len(self.ts_files)
        self.lbl_progress.config(text=f"進度：0 / {len(self.ts_files)}")
        self.emit_log("開始準備轉檔環境...")

        worker = threading.Thread(target=self.run_conversion_pipeline, daemon=True)
        worker.start()

    def run_conversion_pipeline(self):
        if not self.ensure_ffmpeg_ready():
            self.emit_error("找不到 FFmpeg，且自動下載失敗。請檢查網路，或手動放置 ffmpeg.exe。")
            return

        self.process_conversion()

    def process_conversion(self):
        input_dir = self.source_folder.get()
        output_dir = os.path.join(input_dir, "Converted_MP4")

        if not os.path.exists(output_dir):
            try:
                os.makedirs(output_dir)
            except Exception as exc:
                self.emit_log(f"-> 無法建立資料夾: {exc}")
                self.emit_error("任務中止：無法建立輸出資料夾。")
                return

        total = len(self.ts_files)
        success_count = 0
        fail_count = 0

        for index, filename in enumerate(self.ts_files):
            self.emit_log(f"正在處理 ({index + 1}/{total}): {filename}")

            in_file = os.path.join(input_dir, filename)
            out_file = os.path.join(output_dir, os.path.splitext(filename)[0] + ".mp4")
            cmd = [self.ffmpeg_cmd, "-i", in_file, "-c", "copy", "-y", out_file]

            try:
                result = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    creationflags=CREATE_NO_WINDOW,
                )

                if result.returncode == 0:
                    success_count += 1
                    self.emit_log(f"-> 完成: {filename}")
                else:
                    fail_count += 1
                    error_msg = result.stderr.splitlines()[-1] if result.stderr else "未知錯誤"
                    self.emit_log(f"-> FFmpeg 報錯: {error_msg}")

            except Exception as exc:
                fail_count += 1
                self.emit_log(f"-> 執行錯誤: {exc}")

            self.emit_progress(index + 1)

        self.emit_log(f"\n✅ 任務結束！成功 {success_count} 個，失敗 {fail_count} 個。")
        self.emit_done("全部檔案處理完成。")


def main():
    root = tk.Tk()
    VideoConverter(root)
    root.mainloop()


if __name__ == "__main__":
    main()
