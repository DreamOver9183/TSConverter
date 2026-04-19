import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import subprocess
import os
import threading
import queue
import shutil


CREATE_NO_WINDOW = 0x08000000


class VideoConverter:
    def __init__(self, root):
        self.root = root
        self.root.title("TS 快速轉檔器")
        self.root.geometry("780x540")
        self.root.minsize(700, 500)
        self.root.configure(bg="#0b0f14")
        
        # 設定變數
        self.source_folder = tk.StringVar()
        self.ts_files = []
        self.event_queue = queue.Queue()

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
            "success": "#2ea043",
            "danger": "#da3633"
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
            thickness=12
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
            font=self.font_title
        ).pack(anchor="w")
        tk.Label(
            header,
            text="更乾淨的暗色介面，保留原本快速批次轉檔體驗",
            bg=self.colors["bg"],
            fg=self.colors["text_sub"],
            font=self.font_subtitle
        ).pack(anchor="w", pady=(4, 0))

        folder_card = tk.Frame(container, bg=self.colors["card"], bd=0, highlightthickness=1, highlightbackground="#1f2a36")
        folder_card.pack(fill="x", pady=(16, 10))
        folder_inner = tk.Frame(folder_card, bg=self.colors["card"])
        folder_inner.pack(fill="x", padx=14, pady=14)

        tk.Label(
            folder_inner,
            text="來源資料夾",
            bg=self.colors["card"],
            fg=self.colors["text_main"],
            font=self.font_label
        ).grid(row=0, column=0, sticky="w")

        self.lbl_count = tk.Label(
            folder_inner,
            text="尚未載入檔案",
            bg=self.colors["card"],
            fg=self.colors["text_sub"],
            font=self.font_subtitle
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
            disabledforeground=self.colors["text_sub"]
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
            pady=8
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
            pady=8
        )
        self.btn_run.grid(row=2, column=1, sticky="e")

        folder_inner.columnconfigure(0, weight=1)
        folder_inner.columnconfigure(1, weight=1)

        progress_card = tk.Frame(container, bg=self.colors["card_alt"], bd=0, highlightthickness=1, highlightbackground="#223041")
        progress_card.pack(fill="x", pady=(0, 10))
        progress_inner = tk.Frame(progress_card, bg=self.colors["card_alt"])
        progress_inner.pack(fill="x", padx=14, pady=12)

        self.lbl_progress = tk.Label(
            progress_inner,
            text="進度：0 / 0",
            bg=self.colors["card_alt"],
            fg=self.colors["text_main"],
            font=self.font_subtitle
        )
        self.lbl_progress.pack(anchor="w", pady=(0, 8))

        self.progress = ttk.Progressbar(
            progress_inner,
            orient="horizontal",
            mode="determinate",
            style="Modern.Horizontal.TProgressbar"
        )
        self.progress.pack(fill="x")

        log_card = tk.Frame(container, bg=self.colors["card"], bd=0, highlightthickness=1, highlightbackground="#1f2a36")
        log_card.pack(fill="both", expand=True)
        log_inner = tk.Frame(log_card, bg=self.colors["card"])
        log_inner.pack(fill="both", expand=True, padx=14, pady=12)

        tk.Label(
            log_inner,
            text="工作日誌",
            bg=self.colors["card"],
            fg=self.colors["text_main"],
            font=self.font_label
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
            pady=10
        )
        self.txt_log.pack(fill="both", expand=True)

    def log(self, text):
        """更新日誌內容"""
        self.txt_log.config(state="normal")
        self.txt_log.insert("end", text + "\n")
        self.txt_log.see("end")
        self.txt_log.config(state="disabled")

    def process_ui_events(self):
        """在主執行緒處理背景工作送出的 UI 事件。"""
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
                    self.btn_run.config(state="normal")
                    messagebox.showinfo("完成", payload)
        except queue.Empty:
            pass

        self.root.after(100, self.process_ui_events)

    def emit_log(self, text):
        self.event_queue.put(("log", text))

    def emit_progress(self, value):
        self.event_queue.put(("progress", value))

    def emit_done(self, text):
        self.event_queue.put(("done", text))

    def has_ffmpeg(self):
        return shutil.which("ffmpeg") is not None

    def load_folder(self):
        path = filedialog.askdirectory()
        if path:
            try:
                self.source_folder.set(path)
                self.ts_files = sorted(
                    [f for f in os.listdir(path) if f.lower().endswith('.ts')]
                )
                self.lbl_count.config(text=f"共找到 {len(self.ts_files)} 個 TS 檔")
                self.log(f"成功載入資料夾。找到 {len(self.ts_files)} 個 TS 檔案。")
            except Exception as e:
                self.lbl_count.config(text="載入失敗")
                self.log(f"-> 載入資料夾失敗: {str(e)}")

    def start_thread(self):
        """啟動新執行緒，防止 UI 凍結"""
        if not self.has_ffmpeg():
            messagebox.showerror("錯誤", "找不到 ffmpeg 指令。請先安裝 FFmpeg 並加入系統 PATH。")
            return

        if not self.ts_files:
            messagebox.showwarning("提示", "請先選擇包含 TS 檔案的資料夾！")
            return
        
        # 停用按鈕防止重複點擊
        self.btn_run.config(state="disabled")
        self.progress["value"] = 0
        self.progress["maximum"] = len(self.ts_files)
        self.lbl_progress.config(text=f"進度：0 / {len(self.ts_files)}")
        t = threading.Thread(target=self.process_conversion, daemon=True)
        t.start()

    def process_conversion(self):
        input_dir = self.source_folder.get()
        output_dir = os.path.join(input_dir, "Converted_MP4")
        
        if not os.path.exists(output_dir):
            try:
                os.makedirs(output_dir)
            except Exception as e:
                self.emit_log(f"-> 無法建立資料夾: {str(e)}")
                self.emit_done("任務中止：無法建立輸出資料夾。")
                return

        total = len(self.ts_files)
        success_count = 0
        fail_count = 0

        for i, file in enumerate(self.ts_files):
            self.emit_log(f"正在處理 ({i+1}/{total}): {file}")
            
            in_file = os.path.join(input_dir, file)
            out_file = os.path.join(output_dir, os.path.splitext(file)[0] + ".mp4")

            # 指令陣列
            cmd = ['ffmpeg', '-i', in_file, '-c', 'copy', '-y', out_file]
            
            try:
                # 使用 capture_output 抓取 FFmpeg 的錯誤訊息
                result = subprocess.run(
                    cmd, 
                    capture_output=True, 
                    text=True, 
                    encoding='utf-8', # 確保中文路徑不亂碼
                    creationflags=CREATE_NO_WINDOW # 隱藏黑視窗
                )
                
                if result.returncode == 0:
                    success_count += 1
                    self.emit_log(f"-> 完成: {file}")
                else:
                    fail_count += 1
                    # 如果 ffmpeg 回傳錯誤碼，印出最後一行錯誤訊息
                    error_msg = result.stderr.splitlines()[-1] if result.stderr else "未知錯誤"
                    self.emit_log(f"-> FFmpeg 報錯: {error_msg}")
                    
            except FileNotFoundError:
                fail_count += 1
                self.emit_log("-> 系統錯誤: 找不到 'ffmpeg' 指令。請先安裝 FFmpeg 並加入 PATH。")
                break
            except Exception as e:
                fail_count += 1
                self.emit_log(f"-> 執行錯誤: {str(e)}")

            self.emit_progress(i + 1)

        self.emit_log(f"\n✅ 任務結束！成功 {success_count} 個，失敗 {fail_count} 個。")
        self.emit_done("全部檔案處理完成。")

if __name__ == "__main__":
    root = tk.Tk()
    app = VideoConverter(root)
    root.mainloop()