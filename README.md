# 批量影音工坊 BatchMedia Pro v1.3.0

批量將影片檔或音檔轉檔嘅專業程式：**普通模式**一按用途預設、**進階模式**全面專業控制。
跨平台（Windows / macOS / Linux），GUI + CLI 雙模式，引擎為 FFmpeg（打包版內置，零安裝）。

## 界面預覽
![普通模式](assets/gui_normal.png)
![進階模式](assets/gui_advanced.png)

## 普通模式（預設，易用）
1. 加入多個檔案或成個資料夾（可包含子資料夾；有 tkdnd 時可拖放）
2. 揀用途卡（首屏只出常用 6 張大卡，其餘分組／最近使用／搜尋收起，唔逼）：通用 MP4、手機、WhatsApp 細檔案、YouTube、電視、HEVC 細檔案、AV1、
   網頁 WebM、剪輯 ProRes、剪輯 DNxHR、收藏 MKV 無損、只抽音訊（MP3/AAC/FLAC/WAV/Opus）、
   音檔批量轉 MP3/FLAC/AAC/Opus/WAV
3. 畫質（細檔案／平衡／高畫質／無損）、輸出資料夾、保留資料夾結構、檔案已存在政策
4. 一鍵開始，可暫停／繼續／取消；失敗自動跳過續跑；完成報告（成功／失敗／節省空間）

## v1.3.0 新功能
- **安全預設包**：進階模式匯出／匯入可分享 JSON 預設，俾機構同事用同一套設定；
  匯入前逐欄驗證，永遠剔除自訂 FFmpeg 參數、水印本機路徑同「覆蓋」政策，
  剔咗咩三語如實講明；舊版設定 JSON 照收但同樣過驗證
- CLI：`preset-export`／`preset-import`／`convert --preset-file`

## v1.2.0 新功能
- **三語補齊**：繁體中文／简体中文／English 各 134 字串——21 張用途卡、
  8 張工具卡、轉換前預檢、智能推薦理由、常見錯誤訊息全部跟語言切換，
  搜尋跨語言；CLI `--lang zh-Hant|zh-Hans|en`、`--shortcuts`
- **無障礙**：頂欄「♿ 無障礙」——字體三檔（標準／大字／特大字）、
  高對比主題（黑底白字黃掣，≥7:1）、13 個鍵盤快捷鍵
  （Ctrl+O／Ctrl+Enter／Ctrl+F／F1／Ctrl+/- 等）；語言／模式／字體／
  高對比自動記住，下次開啟照用

## v1.1.0 新功能
- **轉換前預檢**：逐檔＋全批預計輸出大小、所需時間、磁碟空間夠唔夠，
  交錯／黑邊／HDR 偵測提示；普通模式一句白話，進階模式完整報告
- **智能推薦**：按解析度／編碼／大小／音訊推薦最合適預設並講理由；
  重複檔案偵測（抽樣 hash，進階可改全 hash／關閉）提示跳過
- **10 秒試轉預覽**：試轉一小段比較大小，推算全片大小，唔影響正式佇列
- **新工具卡**：影片轉 GIF（調色板兩遍）、縮圖聯絡表、合併多個檔案
  （同格式無損、唔同格式自動統一轉碼）、分割影片、去靜音段、
  變速 0.5x–2x、加水印／Logo、音軌分軌匯出
- **歷史紀錄**：最近批量任務、成功／失敗、一鍵重跑、開輸出資料夾；
  設定匯入／匯出 JSON
- **效能／穩定**：平行數按 CPU 核心智能建議、失敗自動換安全參數重試一次、
  輸出完整性驗證（ffprobe＋解碼抽查）
- **一鍵自動化流水線** `automation.py`：測試 → 打包 zip → SHA-256 →
  上載清單（UTF-8／二進制／workflow 分類）→ 合併報告；
  GitHub Actions 打包後自動產生 Release 草稿資產清單（唔真發布）

## 進階模式
- 容器：MP4 / MKV / MOV / WebM / AVI / TS / M4V / MPG / M4A / MP3 / FLAC / WAV / OGG / Opus / AAC / AIFF
- 影片編碼：H.264、H.265、AV1（SVT + libaom）、VP9、VP8、ProRes、DNxHD、DNxHR、
  MPEG-4、MPEG-2、Theora、MJPEG、WebP、無損複製、不要影片
- 音訊編碼：AAC、MP3、Opus、Vorbis、FLAC、ALAC、PCM、AC-3、E-AC-3、DTS（引擎有先顯示）、
  無損複製、不要音訊
- **「有齊所有編碼」誠實實現**：啟動時動態偵測本機 FFmpeg 全部 encoders，
  「瀏覽全部編碼」可搜尋並選用任何一個（自訂編碼欄）；本機未包含嘅常用編碼會標示，
  唔假裝字面上所有專有編碼都可用
- CRF／位元率／目標檔案大小（兩遍編碼）／速度預設／profile／level／像素格式
- 解析度、幀率、自動去黑邊、裁邊、旋轉翻轉、交錯逐場還原流暢（25i→50p）、
  降噪、銳化、HDR 轉 SDR、修剪起訖
- 音訊位元率／採樣率／聲道、響度正規化 loudnorm、音量、混音立體聲
- 字幕保留／燒入／抽出 .srt／不要；多音軌、多字幕軌選擇（全部／第一軌／逐軌編號）
- metadata／章節保留、檔名範本 `{name} {preset} {date} {index}`
- 硬件加速自動偵測（NVENC / QSV / VideoToolbox / AMF / VAAPI），失敗自動退回 CPU
- 平行工作 1–4、逐檔＋整體進度／速度／ETA、重試失敗、清除完成、中斷續跑（狀態檔）
- FFmpeg 指令預覽（可複製）、自訂額外參數（安全解析、唔經 shell）
- 預設儲存／載入 JSON、監察資料夾（watch folder）自動轉檔
- 介面語言：繁體中文／简体中文／English（用途卡／工具卡／預檢／錯誤全跟）

## 安全與誠實
- 只處理用戶有權轉換嘅檔案；不破除 DRM／加密保護
- 輸出先寫暫存檔，成功先改名；失敗唔留爛檔；唔覆蓋原檔（同路徑自動改名）
- 唔用 shell 執行指令，檔名唔會被注入

## CLI
```bash
python3 batch_media.py convert 影片.mp4 資料夾/ --preset universal_mp4 -o 輸出 --parallel 2
python3 batch_media.py convert 音樂/ --preset audio_mp3 --recursive --overwrite skip
python3 batch_media.py --list-presets
python3 batch_media.py --list-codecs
python3 batch_media.py --probe 影片.mp4
python3 batch_media.py watch 監察資料夾 --preset phone -o 輸出
python3 batch_media.py convert 資料夾/ --dry-run -o 輸出      # 只預檢唔轉檔
python3 batch_media.py convert 資料夾/ --skip-duplicates -o 輸出
python3 batch_media.py preview 影片.mp4 -o 輸出              # 10 秒試轉
python3 batch_media.py gif 影片.mp4 -o 輸出
python3 batch_media.py contact-sheet 影片.mp4 -o 輸出
python3 batch_media.py merge a.mp4 b.webm -o 輸出
python3 batch_media.py split 影片.mp4 --seconds 60 -o 輸出
python3 batch_media.py silence 影片.mp4 -o 輸出
python3 batch_media.py speed 影片.mp4 --factor 1.5 -o 輸出
python3 batch_media.py watermark 影片.mp4 --logo logo.png -o 輸出
python3 batch_media.py audio-tracks 影片.mp4 -o 輸出
python3 batch_media.py preset-export 手機預設.json --preset phone --name 機構手機預設
python3 batch_media.py preset-import 手機預設.json
python3 batch_media.py convert 影片/ --preset-file 手機預設.json -o 輸出
python3 batch_media.py history
python3 automation.py            # 一鍵：測試→打包→校驗→清單→報告
```

## 運行／打包
- 源碼版：Python 3.10+（Tkinter）＋系統 FFmpeg，或將 ffmpeg/ffprobe 放 `tools/` 資料夾
- 打包：`python packaging/fetch_codecs.py` 下載 FFmpeg 入 `packaging/bundled-tools/`
  （BtbN GPL 建置／evermeet，連授權檔），再 `pyinstaller packaging/BatchMediaPro.spec`
- GitHub Actions（`.github/workflows/build.yml`）一次打包
  Windows / macOS Apple Silicon / macOS Intel / Linux 並做 smoke test

## 測試
```bash
python3 -m unittest discover -s tests -v
```
生成合成素材（雙音軌＋字幕 MP4、HEVC MKV、WebM、MOV、MP3/FLAC/WAV、交錯 PAL）
實測批量、平行、無損、ProRes/DNxHR、AV1/VP9、抽音訊、目標大小、修剪、loudnorm、
字幕、保留結構、覆蓋政策、失敗跳過、CLI、watch folder，全部以 ffprobe 驗證。

設計借鑑 HandBrake（用途預設／佇列）、Shutter Encoder（剪輯編碼／響度）、
FFmpeg Batch AV Converter（平行／指令預覽）、LosslessCut（無損複製）嘅公開設計概念，
程式碼為原創，唔抄襲任何第三方產品。

## 授權

MIT License 開源，冇廣告版、免費、任何人都可以用。見 [LICENSE](LICENSE)。
