# 變更紀錄

本檔案格式參考 [Keep a Changelog](https://keepachangelog.com/zh-TW/1.1.0/)，
版本號遵循 [語意化版本](https://semver.org/lang/zh-TW/)。

## [v2.0.0] - 2026-08-24

整個專案重構。原本是一支 460 行的 `src/app.py`，GUI、FFmpeg 下載與轉檔迴圈全部
擠在同一個 class 裡；現在拆成可測試的模組架構。

### 修正

- **解決「同樣是 TS 卻轉不動」的問題。** 舊版對每個檔案只發一種指令
  `ffmpeg -i in.ts -c copy -y out.mp4`。`-c copy` 要求 TS 裡的每種編碼都能原封不動
  塞進 MP4，而行車紀錄器的差異剛好都踩在這條線上：PCM／ADPCM 音訊（MP4 沒有對應的
  codec tag）、斷電中止造成的時間戳損毀、從中間切開而缺少 PAT/PMT 的片段。
  現在會先用 ffprobe 探測，再決定從三段策略的哪一段開始，失敗自動降級。
- **解決「原因不明」。** 舊版只保留 FFmpeg stderr 的最後一行，而那幾乎永遠是沒有
  資訊量的 `Conversion failed!`，真正的原因在上面 5–20 行。現在掃描完整輸出並翻成
  中文，同時保留原始記錄供回報問題使用。
- `creationflags` 無條件傳入，導致非 Windows 平台丟 `ValueError`，讓轉檔邏輯完全
  無法在 CI／Linux 上測試。
- 讀取 FFmpeg 輸出時未指定 `errors`，輸出含非 UTF-8 位元組時（zh-TW Windows 常見）
  會 `UnicodeDecodeError` 崩潰。
- FFmpeg 下載器從不抽出 `ffprobe.exe`，導致程式沒有能力在轉檔前檢查檔案內容。
- HEVC 轉出的 MP4 缺少 `hvc1` 標記，在 QuickTime／iPhone 上打不開。

### 新增

- 三段降級轉檔：直接封裝 → 只重新編碼音訊 → 完整重新編碼，已知注定失敗的段會被跳過。
- 拖放檔案與資料夾。
- 平行轉檔，並解析 `-progress` 顯示每個檔案的真實百分比，可隨時中止。
- 合併時間連續的片段成單一 MP4（行車紀錄器常把一趟行程切成數十個短片）。
- 命令列介面 `tsconverter`，含 `--dry-run` 可先檢視每個檔案會用什麼策略。
- 測試套件與 TS fixture，涵蓋各種失敗情境；其中 `null_stream.ts` 是純 Python 產生的
  空位元檔案（PID 0x1FFF 填充封包），不需 FFmpeg 即可重現。
- `LICENSE`（MIT）與 FFmpeg GPL 授權說明。
- GitHub Actions：push/PR 跑測試，推 tag 自動建置並發佈。

### 變更

- 介面改用 CustomTkinter，深淺色跟隨系統；設計 token 集中管理。
- 每個檔案會標示最後用了哪一段轉檔方式，重新編碼過的（有畫質損失）會明確標出。
- 失敗的項目直接顯示原因，可展開查看 FFmpeg 原始輸出。
- `.gitignore` 排除 `*.ts`、`*.mp4` 等個人行車紀錄，`tests/fixtures/` 另開例外。
- 打包腳本補上 `--collect-all`（customtkinter 與 tkinterdnd2 的資源），
  Offline 發佈包同時放入 `ffprobe.exe`。

### 已知限制

- Windows 實機行為（拖放、打包後的 exe、首次自動下載 FFmpeg）尚未經過驗證，
  因此本版先以 pre-release 發佈。

## [v1.1.0] - 2026-04-19

- 調整發佈流程與說明文件。

## [v1.0.0] - 2026-04-19

- 首個發佈版本：暗色 tkinter 介面、批次 TS → MP4 轉檔、首次啟動自動準備 FFmpeg。
