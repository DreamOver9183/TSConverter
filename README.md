# TSConverter

把行車紀錄器的 MPEG-TS 錄影批次轉成 MP4。遇到不相容的編碼會自動降級重試，
轉不動的時候會明確告訴你為什麼。

![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey)
![License](https://img.shields.io/badge/license-MIT-green)

---

## 為什麼需要這個工具

不同廠牌的行車紀錄器雖然都輸出 `.ts`，裡面裝的東西卻差很多。直接用
`ffmpeg -i in.ts -c copy out.mp4` 有相當比例會失敗，而且失敗訊息埋在
FFmpeg 幾十行輸出的中段，很難看出到底怎麼了。

實務上最常見的原因是**時間戳損毀**（行車中斷電，錄影沒有正常收尾）、
**檔案被從中間切開**（開頭沒有 PAT/PMT，讀不到串流資訊）與**尾端封包殘缺**。
編碼本身不相容也可能發生，但新版 FFmpeg 對 MP4 容器的支援已相當寬鬆，
這類問題主要出現在較舊的 FFmpeg 建置上。

TSConverter 的做法是**先探測、再決定策略、失敗就降級**，並且把 FFmpeg 的
錯誤翻譯成看得懂的句子。

## 功能

- **自動降級轉檔** — 三段策略，從無損直接封裝一路退到完整重新編碼
- **看得懂的失敗原因** — 不再只有「未知錯誤」，並附上 FFmpeg 原始記錄
- **拖放** — 檔案或整個資料夾直接拖進視窗
- **平行轉檔** — 依 CPU 核心數同時處理，每個檔案都有即時進度
- **合併連續片段** — 把同一趟行程的數十個短片接成單一 MP4
- **可隨時中止** — 不必等整批跑完
- **深/淺色介面** — 跟隨系統設定
- **命令列介面** — 給自動化與進階使用者

## 安裝

### 一般使用者（Windows）

到 [Releases](../../releases) 下載並解壓縮，雙擊 `TSConverter.exe` 即可。

| 版本 | 說明 |
| --- | --- |
| Online | 體積小，首次啟動需連網下載 FFmpeg |
| Offline | 已內含 FFmpeg，離線可用 |

### 開發者

```bash
git clone https://github.com/DreamOver9183/TSConverter.git
cd TSConverter
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

需要系統上有 `ffmpeg` 與 `ffprobe`。Windows 版在找不到時會自動下載。

## 使用方式

### 圖形介面

```bash
python -m tsconverter
```

把 TS 檔案或資料夾拖進視窗，按「開始轉檔」。輸出預設放在來源旁邊的
`Converted_MP4`。

### 命令列

```bash
# 轉換一個資料夾
python -m tsconverter.cli /path/to/dashcam

# 只看每個檔案會用什麼策略，不實際轉檔
python -m tsconverter.cli /path/to/dashcam --dry-run

# 含子資料夾、四個並行、合併連續片段
python -m tsconverter.cli /path/to/dashcam -r -j 4 --merge

# 只允許無損轉檔（不重新編碼畫面）
python -m tsconverter.cli clip.ts --lossless-only
```

| 參數 | 說明 |
| --- | --- |
| `-o, --output` | 輸出資料夾（預設放在來源旁邊） |
| `-j, --workers` | 同時轉幾個檔案 |
| `-r, --recursive` | 含子資料夾 |
| `--merge` | 合併時間連續的片段 |
| `--lossless-only` | 不做完整重新編碼 |
| `--dry-run` | 只探測並印出策略 |

## 轉檔策略

程式先用 `ffprobe` 讀出實際編碼，再決定從第幾段開始。已知注定失敗的段會被
跳過，省下無謂的嘗試。

| 段 | 做法 | 畫質 | 什麼時候用 |
| --- | --- | --- | --- |
| 1 · 直接封裝 | `-c copy` | 位元無損 | 編碼本來就與 MP4 相容 |
| 2 · 重新編碼音訊 | `-c:v copy -c:a aac` | 畫面無損 | 音訊編碼在你這套 FFmpeg 上進不了 MP4 |
| 3 · 完整重新編碼 | `libx264 + aac` | 有損 | 視訊不相容，或時間戳損毀到無法直接封裝 |

介面上會標明每個檔案最後用了哪一段，所以你會知道哪些檔案的畫面被重新編碼過。

所有段都會套用一組健壯性參數，本身就解掉相當一部分問題：

| 參數 | 作用 |
| --- | --- |
| `-fflags +genpts+discardcorrupt` | 補上缺漏的時間戳、丟棄損毀封包 |
| `-err_detect ignore_err` | 遇到壞封包繼續走，不要整檔放棄 |
| `-analyzeduration 200M -probesize 100M` | 讀得夠久，才找得到開頭缺 PAT/PMT 的串流 |
| `-avoid_negative_ts make_zero` | 把負的時間戳歸零 |
| `-map 0:v:0 -map 0:a:0?` | 明確選第一組串流；`?` 讓沒有錄音的檔案不算失敗 |
| `-movflags +faststart` | 讓 MP4 可以邊下載邊播 |
| `-tag:v hvc1`（HEVC 時） | 否則轉出來的檔案在 QuickTime／iPhone 上打不開 |

## 疑難排解

失敗時介面會顯示下列訊息之一，並可展開看 FFmpeg 的原始輸出。

| 顯示的原因 | 實際情況 | 程式怎麼處理 |
| --- | --- | --- |
| 編碼 X 無法直接封裝進 MP4 | 你這套 FFmpeg 的 MP4 muxer 沒有該編碼的 tag | 自動降到下一段重新編碼 |
| 來源時間戳非單調遞增 | 斷電中止的錄影 | 降級並重建時間軸 |
| 檔案開頭缺少串流資訊 | 從中間切開的片段 | 加大探測範圍後重試 |
| 檔案中沒有任何節目內容 | 空檔或只有填充封包 | 直接判定失敗，不浪費時間重試 |
| 檔案損毀或不是有效的 TS | 讀取時就出錯 | 嘗試容錯模式 |

其他常見狀況：

- **被防毒攔截** — PyInstaller 打包的執行檔常被誤判，需手動加入信任
- **首次啟動很慢** — Online 版正在下載 FFmpeg，只有第一次
- **轉檔很慢** — 若大量檔案走到第三段就會慢，那是真的在重新編碼；可調低同時轉檔數避免搶資源

## 專案結構

```
src/tsconverter/
  ffmpeg.py      FFmpeg/ffprobe 定位、下載、驗證
  probe.py       ffprobe → MediaInfo
  strategy.py    決定要跑哪幾段（純函式）
  diagnosis.py   FFmpeg stderr → 中文原因（純函式）
  convert.py     執行轉檔、解析進度、降級重試
  segments.py    連續片段偵測與合併
  jobs.py        平行排程與取消
  config.py      設定持久化
  cli.py         命令列入口
  gui/           CustomTkinter 介面
tests/           測試與 TS fixture
tools/           fixture 產生器
scripts/         Windows 打包腳本
```

## 測試

```bash
pytest
```

大部分測試是純函式或純位元組驗證，**不需要 FFmpeg**：

- `test_strategy.py` — 策略決策
- `test_diagnosis.py` — 錯誤訊息翻譯
- `test_probe.py` — ffprobe JSON 解析（用錄好的樣本）
- `test_convert.py` — 指令組裝與進度解析
- `test_segments.py` — 片段連續性判斷
- `test_fixtures.py` — TS fixture 的位元組結構
- `test_fallback_ladder.py` — 用假的 FFmpeg 驗證降級邏輯本身

`test_convert_e2e.py` 會真的跑 FFmpeg，環境不具備時自動跳過。

測試用的 TS 檔案說明見 [`tests/fixtures/README.md`](tests/fixtures/README.md)。
重新產生：

```bash
python tools/make_fixtures.py
```

## 打包與發佈（Windows）

```powershell
# 只打包 exe
powershell -ExecutionPolicy Bypass -File .\scripts\build_exe.ps1

# 產生 Online 與 Offline 兩種發佈包
powershell -ExecutionPolicy Bypass -File .\scripts\make_release.ps1 -Version v2.0.0
```

產出：

- `dist\TSConverter.exe`
- `release\TSConverter_v2.0.0_Online.zip`
- `release\TSConverter_v2.0.0_Offline.zip`

## 隱私

行車紀錄器的影片可能包含車牌、住家位置與行車路線。專案的 `.gitignore` 預設
排除 `*.ts`、`*.mp4` 等影音檔案，避免不小心提交上去；`tests/fixtures/` 底下的
合成測試檔另有例外規則。

## 變更紀錄

各版本的變更見 [CHANGELOG.md](CHANGELOG.md)。

## 授權

本專案採 [MIT License](LICENSE)。

TSConverter 本身不含 FFmpeg。程式會在執行期使用系統上的 FFmpeg，或自動下載
[BtbN/FFmpeg-Builds](https://github.com/BtbN/FFmpeg-Builds) 的建置。
**該建置為 GPL 授權**，若你散布內含 `ffmpeg.exe` 的 Offline 發佈包，就必須
一併遵守 FFmpeg 的授權條款。詳見 [ffmpeg.org/legal.html](https://ffmpeg.org/legal.html)。
