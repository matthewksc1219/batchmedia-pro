第三方授權說明
==============
引擎：FFmpeg（https://ffmpeg.org）— LGPL / GPL（視建置選項而定）。
打包流程（packaging/fetch_codecs.py）下載的建置：
  Windows / Linux：BtbN FFmpeg-Builds GPL 建置，下載時連同 LICENSE 放入
                   packaging/bundled-tools/FFMPEG-LICENSE.txt 並隨 App 分發。
  macOS：evermeet.cx 靜態建置。
正式商業發佈前，須按所用建置的授權條款履行義務（如提供對應源碼取得方式、
保留版權聲明），並經法律審閱。
本程式自身程式碼為原創，設計概念借鑑公開產品（HandBrake、Shutter Encoder、
FFmpeg Batch AV Converter、LosslessCut）的功能分類，不含其程式碼或品牌資產。
