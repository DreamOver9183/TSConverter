# TSConverter

一個 Windows 桌面工具，將資料夾內的 .ts 檔案批次轉為 .mp4。

目前專案採單一入口：src/app.py。

## 功能重點

- 暗色系 GUI，可直接操作
- 批次轉檔 + 進度條 + 日誌
- 背景執行緒，避免介面卡死
- 首次可自動準備 FFmpeg

## 專案結構

- src/app.py：唯一主程式（GUI + 轉檔流程 + FFmpeg 準備）
- scripts/build_exe.ps1：打包單一 exe
- scripts/make_release.ps1：產生 GitHub Releases 的 Online/Offline 兩種發佈包
- docs/README_enduser.txt：給最終使用者的超簡版說明
- assets/favicon.ico：應用程式圖示

## 開發者本機執行

```powershell
python .\src\app.py
```

## 打包成 EXE

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\build_exe.ps1
```

完成後可取得：

- dist\\TSConverter.exe

## 一次產生 Release 下載包（建議）

這個腳本會幫你建立兩種包：

- Online：只有 exe，第一次啟動需要網路下載 FFmpeg
- Offline：exe + ffmpeg.exe，離線也可用

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\make_release.ps1 -Version v1.0.0
```

完成後會產出：

- release\TSConverter_v1.0.0_Online.zip
- release\TSConverter_v1.0.0_Offline.zip

## GitHub Releases 發佈流程

1. 到 GitHub 專案頁面
2. 點 Releases -> Draft a new release
3. Tag 輸入版本（例如 v1.0.0）
4. 上傳兩個 zip：Online 與 Offline
5. 說明建議寫明：
   - Online 體積小，但首次需網路
   - Offline 體積較大，但可離線直接用
6. 按 Publish release

## 最終使用者操作（可貼在 Release）

1. 下載 zip 並解壓縮
2. 雙擊 TSConverter.exe
3. 選資料夾後按開始轉檔
4. 轉檔結果在原資料夾下 Converted_MP4

## 注意事項

- 若被防毒攔截，需手動允許執行
- Online 版首次下載 FFmpeg 需要網路
- 目前僅掃描單一資料夾，不遞迴子資料夾
