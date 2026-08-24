# 測試用 TS 檔案

每個檔案對應一種「同樣是 `.ts` 卻轉不動」的真實情境，用來驗證降級策略確實有效。
全部都是 2 秒、320x240 的合成畫面，加起來不到 1 MB，所以直接進版控。

重新產生：

```bash
python tools/make_fixtures.py
```

## 檔案清單

| 檔案 | 內容 | 驗證什麼 |
| --- | --- | --- |
| `null_stream.ts` | 純 null packet（PID `0x1FFF`） | 「空位元檔案」。格式合法但沒有任何節目內容，應給出清楚錯誤而非崩潰 |
| `h264_aac.ts` | H.264 + AAC | 一切正常，第一段直接封裝就成功 |
| `h264_mp2.ts` | H.264 + MP2 | 新版 FFmpeg 可直接封裝，舊版需靠降級 |
| `h264_datastream.ts` | H.264 + 私有資料串流 | 模擬行車紀錄器的 GPS／G-sensor 遙測，驗證資料串流被忽略而非造成失敗 |
| `mpeg2_mp2.ts` | MPEG-2 + MP2 | 老機種的典型組合 |
| `h264_noaudio.ts` | 只有視訊 | 不錄音的機種，驗證 `-map 0:a:0?` 的 optional 標記 |
| `hevc_aac.ts` | HEVC + AAC | 驗證有加上 `-tag:v hvc1`，否則 Apple 裝置播不了 |
| `truncated.ts` | `h264_aac.ts` 砍掉尾巴 | 斷電中止的錄影，刻意切在非 188 位元組邊界 |

## 關於 `null_stream.ts`

這是唯一**不需要 FFmpeg** 就能產生的檔案，用純 Python 寫出來：

- 每個封包固定 188 位元組
- 同步位元組 `0x47`
- PID `0x1FFF` — MPEG-TS 規格保留給填充用的 null packet
- payload 全部填 `0xFF`

因為是確定性的位元組序列，任何環境都能重現出位元完全相同的檔案，
所以 `tests/test_fixtures.py` 的驗證不依賴任何外部工具。

## 注意

專案的 `.gitignore` 會排除 `*.ts` 與 `*.mp4`（避免不小心把個人行車紀錄
提交上去），但特別為這個資料夾開了例外。新增 fixture 時若 `git status`
看不到它，用 `git add -f` 或檢查 `.gitignore` 的例外規則。
