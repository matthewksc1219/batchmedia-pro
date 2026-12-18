#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BatchMedia Pro（批量影音轉檔大師）v1.1.1
批量將影片檔或音檔轉檔：普通模式一鍵用途預設＋進階模式專業控制。
引擎：FFmpeg / ffprobe（打包版內置；源碼版自動偵測 tools/、PATH、常見位置）。
只處理用戶有權轉換的檔案；不破除 DRM／加密保護。
跨平台 Python 3 + Tkinter，零額外依賴。GUI + CLI 雙模式。
"""
from __future__ import annotations
import argparse, hashlib, json, math, os, platform, re, shlex, shutil, signal, subprocess
import sys, threading, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path

VERSION = "1.1.3"
APP_NAME = "BatchMedia Pro"
MEDIA_EXTS = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".ts", ".m2ts", ".mts",
              ".wmv", ".flv", ".mpg", ".mpeg", ".m4v", ".3gp", ".ogv",
              ".mp3", ".m4a", ".aac", ".flac", ".wav", ".ogg", ".opus",
              ".wma", ".aiff", ".aif", ".ape", ".mka", ".ac3", ".eac3", ".dts"}
AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".flac", ".wav", ".ogg", ".opus",
              ".wma", ".aiff", ".aif", ".ape", ".mka", ".ac3", ".eac3", ".dts"}

# ---------------------------------------------------------------- 引擎偵測
def _candidate_dirs() -> list[Path]:
    dirs = []
    try:
        dirs.append(Path(__file__).resolve().parent)
    except Exception:
        pass
    if getattr(sys, "frozen", False):
        dirs.append(Path(sys.executable).resolve().parent)
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            dirs.append(Path(meipass))
    out = []
    for d in dirs:
        out += [d, d / "tools", d / "packaging" / "bundled-tools"]
    if platform.system() == "Darwin":
        out += [Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
    if platform.system() == "Windows":
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.environ.get("LOCALAPPDATA", "")):
            if base:
                out += [Path(base) / "ffmpeg" / "bin", Path(base) / "FFmpeg" / "bin"]
    else:
        out += [Path("/usr/bin"), Path("/usr/local/bin")]
    return out

def find_tool(name: str) -> str | None:
    exe = name + (".exe" if platform.system() == "Windows" else "")
    for d in _candidate_dirs():
        p = d / exe
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return shutil.which(name)

FFMPEG = find_tool("ffmpeg")
FFPROBE = find_tool("ffprobe")
ENGINE_HELP = ("搵唔到 FFmpeg 引擎。打包版已內置引擎；源碼版請安裝 FFmpeg "
               "（Windows: winget install Gyan.FFmpeg；macOS: brew install ffmpeg；"
               "Linux: sudo apt install ffmpeg），或將 ffmpeg/ffprobe 放喺程式同目錄嘅 tools 資料夾。")

def require_engine() -> None:
    if not FFMPEG or not FFPROBE:
        raise RuntimeError(ENGINE_HELP)

_encoder_cache: dict[str, dict] | None = None
def list_encoders(refresh: bool = False) -> dict[str, dict]:
    """動態偵測本機 FFmpeg 全部可用 encoders（誠實：有咩先顯示咩）。"""
    global _encoder_cache
    if _encoder_cache is not None and not refresh:
        return _encoder_cache
    require_engine()
    r = subprocess.run([FFMPEG, "-hide_banner", "-encoders"],
                       capture_output=True, text=True, timeout=30)
    enc: dict[str, dict] = {}
    for line in r.stdout.splitlines():
        m = re.match(r"\s*([VASD][A-Z.]{5})\s+(\S+)\s+(.*)", line)
        if m:
            flags, name, desc = m.groups()
            enc[name] = {"type": flags[0], "flags": flags, "desc": desc.strip()}
    _encoder_cache = enc
    return enc

def ffmpeg_version() -> str:
    if not FFMPEG:
        return "未偵測到 FFmpeg"
    try:
        r = subprocess.run([FFMPEG, "-version"], capture_output=True, text=True, timeout=15)
        return r.stdout.splitlines()[0] if r.stdout else "未知版本"
    except Exception:
        return "未知版本"

# 邏輯編碼 -> 候選 encoder（按優先次序，揀本機真有嘅）
VIDEO_CODECS = {
    "h264": ["libx264", "h264"], "hevc": ["libx265", "hevc"],
    "av1": ["libsvtav1", "libaom-av1", "librav1e"],
    "av1_aom": ["libaom-av1"], "vp9": ["libvpx-vp9"], "vp8": ["libvpx"],
    "prores": ["prores_ks", "prores"], "dnxhd": ["dnxhd"], "dnxhr": ["dnxhd"],
    "mpeg4": ["libxvid", "mpeg4"], "mpeg2": ["mpeg2video"],
    "theora": ["libtheora"], "mjpeg": ["mjpeg"], "webp": ["libwebp_anim"],
    "copy": ["copy"], "none": ["none"],
}
AUDIO_CODECS = {
    "aac": ["aac"], "mp3": ["libmp3lame", "libshine"], "opus": ["libopus"],
    "vorbis": ["libvorbis", "vorbis"], "flac": ["flac"], "alac": ["alac"],
    "pcm": ["pcm_s16le"], "ac3": ["ac3"], "eac3": ["eac3"], "dts": ["dca"],
    "copy": ["copy"], "none": ["none"],
}
VIDEO_LABELS = {"h264": "H.264", "hevc": "H.265 / HEVC", "av1": "AV1 (SVT)",
                "av1_aom": "AV1 (libaom)", "vp9": "VP9", "vp8": "VP8",
                "prores": "Apple ProRes", "dnxhd": "DNxHD", "dnxhr": "DNxHR",
                "mpeg4": "MPEG-4", "mpeg2": "MPEG-2", "theora": "Theora",
                "mjpeg": "MJPEG", "webp": "WebP 動畫",
                "copy": "無損複製 (stream copy)", "none": "不要影片"}
AUDIO_LABELS = {"aac": "AAC", "mp3": "MP3", "opus": "Opus", "vorbis": "Vorbis",
                "flac": "FLAC 無損", "alac": "ALAC 無損", "pcm": "PCM WAV",
                "ac3": "AC-3", "eac3": "E-AC-3", "dts": "DTS",
                "copy": "無損複製 (stream copy)", "none": "不要音訊"}
HW_ENCODERS = {  # 邏輯編碼 -> {硬件: encoder}
    "h264": {"nvenc": "h264_nvenc", "qsv": "h264_qsv",
             "videotoolbox": "h264_videotoolbox", "amf": "h264_amf", "vaapi": "h264_vaapi"},
    "hevc": {"nvenc": "hevc_nvenc", "qsv": "hevc_qsv",
             "videotoolbox": "hevc_videotoolbox", "amf": "hevc_amf", "vaapi": "hevc_vaapi"},
    "av1": {"nvenc": "av1_nvenc", "qsv": "av1_qsv", "amf": "av1_amf", "vaapi": "av1_vaapi"},
}
CONTAINERS = ["mp4", "mkv", "mov", "webm", "avi", "ts", "m4v", "mpg",
              "m4a", "mp3", "flac", "wav", "ogg", "opus", "aac", "aiff"]

def resolve_encoder(logical: str, kind: str, encoders: dict | None = None) -> str | None:
    if logical in ("copy", "none"):
        return logical
    if logical.startswith("custom:"):
        name = logical[7:]
        enc = encoders if encoders is not None else list_encoders()
        return name if name in enc else None
    table = VIDEO_CODECS if kind == "video" else AUDIO_CODECS
    enc = encoders if encoders is not None else list_encoders()
    for cand in table.get(logical, [logical]):
        if cand in enc:
            return cand
    return None

def codec_availability() -> dict:
    enc = list_encoders()
    return {
        "video": {k: resolve_encoder(k, "video", enc) for k in VIDEO_CODECS},
        "audio": {k: resolve_encoder(k, "audio", enc) for k in AUDIO_CODECS},
        "hw": {f"{c}_{h}": (e if e in enc else None)
               for c, m in HW_ENCODERS.items() for h, e in m.items()},
        "total_encoders": len(enc),
    }

# ---------------------------------------------------------------- 探測
@dataclass
class MediaInfo:
    path: str
    duration: float = 0.0
    size: int = 0
    width: int = 0
    height: int = 0
    vcodec: str = ""
    acodec: str = ""
    fps: float = 0.0
    interlaced: bool = False
    hdr: bool = False
    audio_streams: list = field(default_factory=list)
    subtitle_streams: list = field(default_factory=list)
    video_streams: list = field(default_factory=list)
    error: str = ""
    @property
    def is_audio_only(self) -> bool:
        return not self.video_streams
    def summary(self) -> str:
        if self.error:
            return f"無法讀取：{self.error}"
        parts = []
        if self.width:
            parts.append(f"{self.width}×{self.height}")
        if self.vcodec:
            parts.append(self.vcodec)
        if self.acodec:
            parts.append(self.acodec)
        return " · ".join(parts)

def probe(path: str | Path) -> MediaInfo:
    p = Path(path)
    info = MediaInfo(path=str(p))
    try:
        info.size = p.stat().st_size
    except OSError:
        info.error = "檔案不存在"
        return info
    if not FFPROBE:
        info.error = "缺 ffprobe"
        return info
    try:
        r = subprocess.run([FFPROBE, "-v", "error", "-show_format", "-show_streams",
                            "-of", "json", str(p)],
                           capture_output=True, text=True, timeout=60)
        data = json.loads(r.stdout or "{}")
    except Exception as exc:
        info.error = str(exc)
        return info
    fmt = data.get("format", {})
    try:
        info.duration = float(fmt.get("duration") or 0)
    except (TypeError, ValueError):
        pass
    for s in data.get("streams", []):
        t = s.get("codec_type")
        entry = {"index": s.get("index"), "codec": s.get("codec_name", ""),
                 "lang": (s.get("tags") or {}).get("language", ""),
                 "title": (s.get("tags") or {}).get("title", ""),
                 "channels": s.get("channels"), "width": s.get("width"),
                 "height": s.get("height")}
        if t == "video" and s.get("disposition", {}).get("attached_pic") != 1:
            info.video_streams.append(entry)
            if not info.vcodec:
                info.vcodec = s.get("codec_name", "")
                info.width, info.height = s.get("width") or 0, s.get("height") or 0
                rate = s.get("avg_frame_rate") or s.get("r_frame_rate") or "0/1"
                try:
                    num, den = rate.split("/")
                    info.fps = float(num) / float(den) if float(den) else 0
                except Exception:
                    pass
                info.interlaced = s.get("field_order") not in (None, "progressive", "unknown")
                info.hdr = s.get("color_transfer") in ("smpte2084", "arib-std-b67")
                if not info.duration and s.get("duration"):
                    info.duration = float(s["duration"])
        elif t == "audio":
            info.audio_streams.append(entry)
            if not info.acodec:
                info.acodec = s.get("codec_name", "")
        elif t == "subtitle":
            info.subtitle_streams.append(entry)
    if not info.video_streams and not info.audio_streams:
        info.error = "搵唔到影片／音訊軌（可能已損壞或受保護）"
    return info

def fmt_duration(sec: float) -> str:
    if not sec:
        return "--:--"
    sec = int(round(sec))
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"

def fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return f"{n:.1f} GB"

def parse_time(text: str) -> float:
    """'90' / '1:30' / '00:01:30.5' -> 秒"""
    text = (text or "").strip()
    if not text:
        return 0.0
    parts = text.split(":")
    try:
        vals = [float(x) for x in parts]
    except ValueError:
        raise ValueError(f"時間格式唔啱：{text}（可用 90、1:30、00:01:30）")
    total = 0.0
    for v in vals:
        total = total * 60 + v
    return total

# ---------------------------------------------------------------- 設定與預設
@dataclass
class Settings:
    preset: str = "universal_mp4"
    container: str = "mp4"
    vcodec: str = "h264"
    acodec: str = "aac"
    quality: str = "balanced"      # small / balanced / high / lossless
    crf: int | None = None
    vbitrate: str = ""             # 例 4000k
    target_mb: float = 0.0         # >0 用兩遍編碼達目標大小
    speed: str = "medium"
    profile: str = ""
    level: str = ""
    pix_fmt: str = ""
    width: int = 0
    height: int = 0
    fps: float = 0.0
    autocrop: bool = False
    crop: str = ""                 # w:h:x:y
    rotate: int = 0                # 0/90/180/270
    hflip: bool = False
    vflip: bool = False
    deinterlace: bool = False      # 交錯逐場還原，流暢優先
    denoise: bool = False
    sharpen: bool = False
    hdr_sdr: bool = False
    trim_start: str = ""
    trim_end: str = ""
    abitrate: str = "192k"
    sample_rate: int = 0
    channels: int = 0
    loudnorm: bool = False
    volume_db: float = 0.0
    downmix_stereo: bool = False
    subtitle_mode: str = "keep"    # keep / burn / extract / none
    audio_tracks: str = "all"      # all / first / "0,2"
    subtitle_tracks: str = "all"
    keep_metadata: bool = True
    keep_chapters: bool = True
    hwaccel: str = "auto"          # auto / off / nvenc / qsv / videotoolbox / amf / vaapi
    parallel: int = 1
    overwrite: str = "rename"      # skip / rename / overwrite
    keep_structure: bool = False
    name_template: str = "{name}"
    extra_args: str = ""
    prores_profile: int = 3        # 0 proxy 1 lt 2 standard 3 hq 4 4444
    dnxhr_profile: str = "dnxhr_hq"
    resume: bool = True
    # v1.1.0 工具與自動化
    tool: str = "convert"
    gif_fps: int = 12
    gif_width: int = 480
    sheet_cols: int = 4
    sheet_rows: int = 4
    sheet_width: int = 320
    split_seconds: float = 60.0
    silence_threshold: str = "-50dB"
    silence_duration: float = 0.5
    speed_factor: float = 1.0
    watermark_path: str = ""
    watermark_pos: str = "bottom-right"
    watermark_opacity: float = 0.8
    watermark_scale: float = 0.2
    verify_output: bool = True
    auto_retry: bool = True
    duplicate_check: str = "sample"  # off / sample / full
    record_history: bool = True

    def to_dict(self) -> dict:
        return asdict(self)
    @classmethod
    def from_dict(cls, d: dict) -> "Settings":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in (d or {}).items() if k in known})

# 用途預設：普通模式卡片。crf 為 balanced 基準，畫質滑桿再調整。
PRESETS: dict[str, dict] = {
    "universal_mp4": dict(label="通用 MP4", desc="任何裝置都播到 · H.264", icon="🎬",
        container="mp4", vcodec="h264", acodec="aac", crf=20, abitrate="192k"),
    "phone": dict(label="手機", desc="720p 細檔案 · H.264", icon="📱",
        container="mp4", vcodec="h264", acodec="aac", crf=23, abitrate="128k",
        width=1280, height=720),
    "whatsapp": dict(label="WhatsApp 細檔案", desc="480p 傳送快", icon="💬",
        container="mp4", vcodec="h264", acodec="aac", crf=26, abitrate="96k",
        width=854, height=480),
    "youtube": dict(label="YouTube 上載", desc="高畫質 H.264", icon="▶️",
        container="mp4", vcodec="h264", acodec="aac", crf=17, abitrate="320k", speed="slow"),
    "tv": dict(label="電視 / 電視盒", desc="1080p H.264", icon="📺",
        container="mp4", vcodec="h264", acodec="aac", crf=19, abitrate="256k",
        width=1920, height=1080),
    "hevc_small": dict(label="HEVC 細檔案", desc="慳一半空間 · H.265", icon="🗜️",
        container="mp4", vcodec="hevc", acodec="aac", crf=24, abitrate="160k"),
    "av1": dict(label="AV1 最細", desc="最新編碼 · 慢但細", icon="🚀",
        container="mp4", vcodec="av1", acodec="opus", crf=30, abitrate="128k", speed="6"),
    "webm": dict(label="網頁 WebM", desc="VP9 + Opus", icon="🌐",
        container="webm", vcodec="vp9", acodec="opus", crf=31, abitrate="128k"),
    "prores": dict(label="剪輯 ProRes", desc="Final Cut / Premiere", icon="🎞️",
        container="mov", vcodec="prores", acodec="pcm", crf=None, abitrate=""),
    "dnxhr": dict(label="剪輯 DNxHR", desc="Premiere / Avid", icon="🎞️",
        container="mov", vcodec="dnxhr", acodec="pcm", crf=None, abitrate=""),
    "mkv_copy": dict(label="收藏 MKV 無損", desc="原畫原聲複製 · 最快", icon="💎",
        container="mkv", vcodec="copy", acodec="copy", crf=None, abitrate=""),
    "extract_mp3": dict(label="只抽音訊 MP3", desc="由影片抽聲", icon="🎵",
        container="mp3", vcodec="none", acodec="mp3", crf=None, abitrate="192k"),
    "extract_aac": dict(label="只抽音訊 AAC", desc="由影片抽聲", icon="🎵",
        container="m4a", vcodec="none", acodec="aac", crf=None, abitrate="192k"),
    "extract_flac": dict(label="只抽音訊 FLAC", desc="無損抽聲", icon="🎵",
        container="flac", vcodec="none", acodec="flac", crf=None, abitrate=""),
    "extract_wav": dict(label="只抽音訊 WAV", desc="無損抽聲", icon="🎵",
        container="wav", vcodec="none", acodec="pcm", crf=None, abitrate=""),
    "extract_opus": dict(label="只抽音訊 Opus", desc="細檔案高音質", icon="🎵",
        container="opus", vcodec="none", acodec="opus", crf=None, abitrate="128k"),
    "audio_mp3": dict(label="音檔轉 MP3", desc="批量音樂轉檔", icon="🎧",
        container="mp3", vcodec="none", acodec="mp3", crf=None, abitrate="192k"),
    "audio_flac": dict(label="音檔轉 FLAC", desc="無損收藏", icon="🎧",
        container="flac", vcodec="none", acodec="flac", crf=None, abitrate=""),
    "audio_aac": dict(label="音檔轉 AAC", desc="iPhone / Apple", icon="🎧",
        container="m4a", vcodec="none", acodec="aac", crf=None, abitrate="256k"),
    "audio_opus": dict(label="音檔轉 Opus", desc="最細高音質", icon="🎧",
        container="opus", vcodec="none", acodec="opus", crf=None, abitrate="128k"),
    "audio_wav": dict(label="音檔轉 WAV", desc="無損 PCM", icon="🎧",
        container="wav", vcodec="none", acodec="pcm", crf=None, abitrate=""),
}
# 用途分組（v1.1.1 版面寬鬆化）：普通模式首屏只突出「常用」6 張大卡，
# 其餘收起分組／搜尋／最近使用，21 張卡一張不少。四組合共必須等於 PRESETS 全集。
PRESET_GROUPS: dict[str, list[str]] = {
    "common": ["universal_mp4", "phone", "whatsapp", "youtube", "tv", "hevc_small"],
    "archive_edit": ["av1", "webm", "prores", "dnxhr", "mkv_copy"],
    "extract_audio": ["extract_mp3", "extract_aac", "extract_flac",
                      "extract_wav", "extract_opus"],
    "audio_convert": ["audio_mp3", "audio_flac", "audio_aac",
                      "audio_opus", "audio_wav"],
}
PRESET_GROUP_KEYS = ["recent", *PRESET_GROUPS, "all"]

def preset_group_of(name: str) -> str:
    for key, names in PRESET_GROUPS.items():
        if name in names:
            return key
    return "common"

def search_presets(query: str) -> list[str]:
    """按名稱／說明／格式／編碼搜尋用途卡；空字串回全部。"""
    q = (query or "").strip().casefold()
    if not q:
        return list(PRESETS)
    out = []
    for name, p in PRESETS.items():
        hay = " ".join([name, p["label"], p["desc"], p["container"],
                        p["vcodec"], p["acodec"]]).casefold()
        if q in hay:
            out.append(name)
    return out

def recent_presets(history: list[dict] | None = None, limit: int = 6) -> list[str]:
    """由歷史紀錄抽最近用過嘅用途（新至舊、去重、只留有效預設）。"""
    entries = load_history(50) if history is None else history
    out: list[str] = []
    for e in entries:
        name = ((e or {}).get("settings") or {}).get("preset")
        if name in PRESETS and name not in out:
            out.append(name)
        if len(out) >= limit:
            break
    return out

def visible_presets(group: str = "common", query: str = "",
                    recent: list[str] | None = None) -> list[str]:
    """決定普通模式而家顯示邊啲卡：搜尋優先，其次最近／全部／分組。"""
    if (query or "").strip():
        return search_presets(query)
    if group == "recent":
        return [n for n in (recent or []) if n in PRESETS]
    if group == "all":
        return list(PRESETS)
    return list(PRESET_GROUPS.get(group, PRESET_GROUPS["common"]))

QUALITY_OFFSET = {"small": 6, "balanced": 0, "high": -4, "lossless": None}
QUALITY_LABELS = {"small": "細檔案", "balanced": "平衡", "high": "高畫質", "lossless": "無損"}

def settings_from_preset(name: str, base: Settings | None = None) -> Settings:
    if name not in PRESETS:
        raise ValueError(f"未知預設：{name}（可用：{', '.join(PRESETS)}）")
    s = Settings.from_dict(base.to_dict()) if base else Settings()
    p = PRESETS[name]
    s.preset = name
    for k in ("container", "vcodec", "acodec", "crf", "abitrate", "speed",
              "width", "height"):
        if k in p:
            setattr(s, k, p[k])
        elif k in ("width", "height"):
            setattr(s, k, 0)
    if "speed" not in p:
        s.speed = "medium"
    return s

def effective_crf(s: Settings) -> int | None:
    if s.crf is None:
        return None
    if s.quality == "lossless":
        return 0
    off = QUALITY_OFFSET.get(s.quality, 0) or 0
    return max(0, min(63, s.crf + off))

# ---------------------------------------------------------------- 指令建構
def _escape_filter_path(path: str) -> str:
    p = path.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    return p

def detect_crop(ffmpeg: str, src: str, duration: float) -> str:
    """cropdetect 抽樣偵測黑邊，回傳 crop=w:h:x:y 或空字串。"""
    ss = max(0.0, duration * 0.25)
    try:
        r = subprocess.run([ffmpeg, "-hide_banner", "-ss", str(ss), "-i", src,
                            "-t", "3", "-vf", "cropdetect=24:16:0", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=60)
        crops = re.findall(r"crop=(\d+:\d+:\d+:\d+)", r.stderr)
        return crops[-1] if crops else ""
    except Exception:
        return ""

def _track_indices(spec: str, total: int) -> list[int]:
    if total == 0:
        return []
    spec = (spec or "all").strip().lower()
    if spec == "all":
        return list(range(total))
    if spec == "first":
        return [0]
    out = []
    for part in spec.split(","):
        part = part.strip()
        if part.isdigit() and int(part) < total:
            out.append(int(part))
    return out or [0]

def build_command(s: Settings, src: str, dst: str, info: MediaInfo,
                  encoders: dict | None = None, pass_no: int = 0,
                  passlog: str = "", force_cpu: bool = False) -> tuple[list[str], list[str]]:
    """回傳 (指令, 備註)。pass_no 1/2 = 目標大小兩遍編碼。"""
    require_engine()
    enc = encoders if encoders is not None else list_encoders()
    notes: list[str] = []
    cmd = [FFMPEG, "-hide_banner", "-nostdin", "-y"]
    start = parse_time(s.trim_start)
    end = parse_time(s.trim_end)
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", src]
    if end and end > start:
        cmd += ["-t", f"{end - start:.3f}"]
    audio_only = s.vcodec == "none" or s.container in (
        "mp3", "m4a", "flac", "wav", "ogg", "opus", "aac", "aiff")
    copy_all = s.vcodec == "copy" and s.acodec == "copy" and not audio_only

    # ---- 軌道對應
    if copy_all and s.subtitle_mode in ("keep", "extract"):
        cmd += ["-map", "0", "-map", "-0:d?"]  # 保留全部軌（除數據軌）
    else:
        if not audio_only and info.video_streams:
            cmd += ["-map", "0:v:0"]
        elif not audio_only and not info.video_streams:
            notes.append("來源係純音檔，自動只轉音訊")
            audio_only = True
        if s.acodec != "none":
            track_spec = s.audio_tracks
            if s.container in ("mp3", "flac", "wav", "ogg", "opus", "aac", "aiff") \
                    and len(info.audio_streams) > 1 and track_spec == "all":
                track_spec = "first"
                notes.append(f"{s.container.upper()} 只支援單音軌，已取第一軌")
            for i in _track_indices(track_spec, len(info.audio_streams)):
                cmd += ["-map", f"0:a:{i}"]
        if not audio_only and s.subtitle_mode == "keep":
            for i in _track_indices(s.subtitle_tracks, len(info.subtitle_streams)):
                cmd += ["-map", f"0:s:{i}"]
    cmd += ["-map_metadata", "0" if s.keep_metadata else "-1"]
    cmd += ["-map_chapters", "0" if s.keep_chapters else "-1"]

    # ---- 影片
    if audio_only or s.vcodec == "none":
        cmd += ["-vn"]
    elif s.vcodec == "copy":
        cmd += ["-c:v", "copy"]
        if any([s.width, s.autocrop, s.rotate, s.deinterlace, s.denoise,
                s.sharpen, s.hdr_sdr, s.subtitle_mode == "burn"]):
            notes.append("無損複製模式唔可以加濾鏡，已忽略濾鏡設定")
    else:
        venc = None
        hw = "off" if force_cpu else s.hwaccel
        if hw != "off" and s.vcodec in HW_ENCODERS:
            order = [hw] if hw != "auto" else (
                ["videotoolbox"] if platform.system() == "Darwin" else
                ["nvenc", "qsv", "amf", "vaapi"])
            for h in order:
                cand = HW_ENCODERS[s.vcodec].get(h)
                if cand and cand in enc:
                    if h == "vaapi" and (s.subtitle_mode == "burn" or s.hdr_sdr):
                        continue
                    venc = cand
                    notes.append(f"硬件加速：{cand}（失敗自動退回 CPU）")
                    break
        if not venc:
            venc = resolve_encoder(s.vcodec, "video", enc)
        if not venc:
            label = VIDEO_LABELS.get(s.vcodec, s.vcodec)
            raise RuntimeError(f"本機 FFmpeg 未包含 {label} 編碼器，無法使用此設定"
                               "（請改用其他編碼或安裝完整版 FFmpeg）")
        cmd += ["-c:v", venc]
        is_hw = any(x in venc for x in ("nvenc", "qsv", "videotoolbox", "amf", "vaapi"))
        crf = effective_crf(s)
        if s.target_mb > 0 and pass_no:
            dur = max(1.0, (end - start) if end > start else info.duration - start)
            abit = 0
            if s.acodec not in ("none", "copy", "flac", "pcm", "alac"):
                m = re.match(r"(\d+)", s.abitrate or "128")
                abit = int(m.group(1)) * 1000 if m else 128000
            total_bits = s.target_mb * 1024 * 1024 * 8 * 0.97
            vbit = max(50_000, int(total_bits / dur) - abit)
            cmd += ["-b:v", str(vbit), "-maxrate", str(int(vbit * 1.2)),
                    "-bufsize", str(vbit * 2)]
            cmd += ["-pass", str(pass_no), "-passlogfile", passlog]
        elif s.vbitrate:
            cmd += ["-b:v", s.vbitrate]
        elif s.vcodec == "prores":
            cmd += ["-profile:v", str(s.prores_profile), "-vendor", "apl0"]
        elif s.vcodec in ("dnxhd", "dnxhr"):
            cmd += ["-profile:v", s.dnxhr_profile if s.vcodec == "dnxhr" else "dnxhd"]
        elif crf is not None:
            if is_hw:
                if "nvenc" in venc:
                    cmd += ["-rc", "vbr", "-cq", str(crf), "-b:v", "0"]
                elif "qsv" in venc:
                    cmd += ["-global_quality", str(crf)]
                elif "videotoolbox" in venc:
                    cmd += ["-q:v", str(max(1, 100 - crf * 2))]
                elif "amf" in venc:
                    cmd += ["-rc", "cqp", "-qp_i", str(crf), "-qp_p", str(crf)]
                elif "vaapi" in venc:
                    cmd += ["-qp", str(crf)]
            elif venc in ("libvpx-vp9", "libvpx"):
                cmd += ["-crf", str(crf), "-b:v", "0", "-row-mt", "1"]
            elif venc in ("libsvtav1", "libaom-av1", "librav1e"):
                cmd += ["-crf", str(crf), "-b:v", "0"]
            else:
                cmd += ["-crf", str(crf)]
        if not is_hw and s.vcodec in ("h264", "hevc", "av1", "av1_aom", "vp9", "vp8", "mpeg4"):
            sp = s.speed or "medium"
            if venc == "libsvtav1" and not str(sp).isdigit():
                sp = "6"
            if venc == "libaom-av1" and not str(sp).isdigit():
                cmd += ["-cpu-used", "4"]
            elif venc in ("libvpx-vp9", "libvpx"):
                cmd += ["-deadline", "good", "-cpu-used", "2"]
            else:
                cmd += ["-preset", str(sp)]
        if s.profile and s.vcodec in ("h264", "hevc"):
            cmd += ["-profile:v", s.profile]
        if s.level and s.vcodec in ("h264", "hevc"):
            cmd += ["-level", s.level]
        if s.vcodec == "hevc" and s.container in ("mp4", "mov", "m4v"):
            cmd += ["-tag:v", "hvc1"]
        if s.pix_fmt:
            cmd += ["-pix_fmt", s.pix_fmt]
        elif s.vcodec == "prores":
            cmd += ["-pix_fmt", "yuv422p10le"]
        elif s.vcodec in ("dnxhd", "dnxhr"):
            cmd += ["-pix_fmt", "yuv422p"]
        # 濾鏡鏈
        vf: list[str] = []
        if s.deinterlace:
            vf.append("bwdif=mode=send_field:parity=auto:deint=all")
            notes.append("交錯逐場還原（例 25i→50p）流暢優先")
        crop = s.crop
        if s.autocrop and not crop:
            crop = detect_crop(FFMPEG, src, info.duration)
            if crop:
                notes.append(f"自動去黑邊 crop={crop}")
        if crop:
            vf.append(f"crop={crop}")
        if s.rotate == 90:
            vf.append("transpose=1")
        elif s.rotate == 270:
            vf.append("transpose=2")
        elif s.rotate == 180:
            vf.append("hflip,vflip")
        if s.hflip:
            vf.append("hflip")
        if s.vflip:
            vf.append("vflip")
        if s.hdr_sdr:
            if "zscale" in _filters():
                vf.append("zscale=t=linear:npl=100,format=gbrpf32le,"
                          "zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
                          "zscale=t=bt709:m=bt709:r=tv,format=yuv420p")
            else:
                vf.append("eq=brightness=0.02:saturation=1.05,format=yuv420p")
                notes.append("本機 FFmpeg 缺 zscale，HDR→SDR 用近似調整")
        if s.denoise:
            vf.append("hqdn3d=4:3:6:4.5")
        if s.sharpen:
            vf.append("unsharp=5:5:0.8:5:5:0.0")
        if s.width or s.height:
            w = s.width or -2
            h = s.height or -2
            # 只縮小唔放大（預設卡用）：min(iw,W) 保持比例
            if s.width and s.height:
                vf.append(f"scale='min({s.width},iw)':'min({s.height},ih)'"
                          ":force_original_aspect_ratio=decrease:flags=lanczos,"
                          "scale=trunc(iw/2)*2:trunc(ih/2)*2")
            else:
                vf.append(f"scale={w}:{h}:flags=lanczos")
        if s.subtitle_mode == "burn" and info.subtitle_streams:
            vf.append(f"subtitles='{_escape_filter_path(src)}'")
            notes.append("字幕燒入畫面（第一條字幕軌）")
        if s.fps:
            vf.append(f"fps={s.fps}")
        if vf:
            cmd += ["-vf", ",".join(vf)]

    # ---- 音訊
    if pass_no == 1:
        cmd += ["-an"]
    elif s.acodec == "none":
        cmd += ["-an"]
    elif s.acodec == "copy":
        cmd += ["-c:a", "copy"]
    else:
        aenc = resolve_encoder(s.acodec, "audio", enc)
        if not aenc:
            label = AUDIO_LABELS.get(s.acodec, s.acodec)
            raise RuntimeError(f"本機 FFmpeg 未包含 {label} 編碼器，無法使用此設定")
        cmd += ["-c:a", aenc]
        if s.acodec not in ("flac", "pcm", "alac") and s.abitrate:
            cmd += ["-b:a", s.abitrate]
        if s.sample_rate:
            cmd += ["-ar", str(s.sample_rate)]
        if s.channels:
            cmd += ["-ac", str(s.channels)]
        elif s.downmix_stereo:
            cmd += ["-ac", "2"]
        af: list[str] = []
        if s.loudnorm:
            af.append("loudnorm=I=-16:TP=-1.5:LRA=11")
        if s.volume_db:
            af.append(f"volume={s.volume_db}dB")
        if af:
            cmd += ["-af", ",".join(af)]

    # ---- 字幕軌編碼
    if not audio_only and s.subtitle_mode == "keep" and info.subtitle_streams \
            and not copy_all:
        if s.container in ("mp4", "mov", "m4v"):
            cmd += ["-c:s", "mov_text"]
        elif s.container == "webm":
            cmd += ["-c:s", "webvtt"]
        else:
            cmd += ["-c:s", "copy"]

    if s.extra_args.strip():
        extra = shlex.split(s.extra_args)
        if any(a in ("-i",) for a in extra):
            raise ValueError("自訂參數唔可以包含 -i（安全限制）")
        cmd += extra
    if s.container in ("mp4", "mov", "m4v", "m4a") and pass_no != 1:
        cmd += ["-movflags", "+faststart"]
    cmd += ["-progress", "pipe:1", "-nostats"]
    if pass_no == 1:
        cmd += ["-f", "null", "NUL" if platform.system() == "Windows" else "/dev/null"]
    else:
        cmd += [dst]
    return cmd, notes

_filter_cache: set | None = None
def _filters() -> set:
    global _filter_cache
    if _filter_cache is None:
        try:
            r = subprocess.run([FFMPEG, "-hide_banner", "-filters"],
                               capture_output=True, text=True, timeout=30)
            _filter_cache = set(re.findall(r"^\s*[TSC.]{3}\s+(\S+)", r.stdout, re.M))
        except Exception:
            _filter_cache = set()
    return _filter_cache

# ---------------------------------------------------------------- 批量引擎
@dataclass
class Job:
    src: str
    settings: Settings
    rel_dir: str = ""              # 保留資料夾結構時相對路徑
    info: MediaInfo | None = None
    status: str = "等待"           # 等待/轉換中/完成/失敗/跳過/取消
    progress: float = 0.0
    speed: str = ""
    eta: str = ""
    output: str = ""
    error: str = ""
    notes: list = field(default_factory=list)
    in_size: int = 0
    out_size: int = 0

def collect_files(paths: list[str], recursive: bool = True) -> list[tuple[str, str]]:
    """回傳 [(檔案, 相對資料夾)]，只收影音副檔名，去重。"""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw in paths:
        p = Path(raw).expanduser()
        if p.is_file():
            if str(p) not in seen:
                seen.add(str(p)); out.append((str(p), ""))
        elif p.is_dir():
            it = p.rglob("*") if recursive else p.glob("*")
            for f in sorted(it):
                if f.is_file() and f.suffix.lower() in MEDIA_EXTS \
                        and str(f) not in seen:
                    seen.add(str(f))
                    rel = str(f.parent.relative_to(p)) if recursive else ""
                    out.append((str(f), "" if rel == "." else rel))
    return out

def output_path(job: Job, out_dir: Path, index: int) -> Path:
    s = job.settings
    src = Path(job.src)
    name = s.name_template or "{name}"
    name = (name.replace("{name}", src.stem)
                .replace("{preset}", s.preset)
                .replace("{date}", datetime.now().strftime("%Y%m%d"))
                .replace("{index}", f"{index:03d}"))
    name = re.sub(r'[\\/:*?"<>|]', "_", name).strip() or src.stem
    folder = out_dir / job.rel_dir if (s.keep_structure and job.rel_dir) else out_dir
    return folder / f"{name}.{s.container}"

def _unique_path(p: Path) -> Path:
    if not p.exists():
        return p
    for i in range(1, 10000):
        cand = p.with_name(f"{p.stem} ({i}){p.suffix}")
        if not cand.exists():
            return cand
    return p

_HW_BAD: set = set()  # 已證實唔用得嘅硬件編碼（例：有 encoder 但冇 GPU）

class BatchRunner:
    """平行佇列：逐檔進度、暫停/繼續/取消、失敗跳過、狀態檔續跑。"""
    def __init__(self, jobs: list[Job], out_dir: str, on_update=None, on_log=None):
        self.jobs = jobs
        self.out_dir = Path(out_dir).expanduser()
        self.on_update = on_update or (lambda job: None)
        self.on_log = on_log or (lambda msg: None)
        self.cancelled = threading.Event()
        self.paused = threading.Event()
        self._procs: dict[int, subprocess.Popen] = {}
        self._lock = threading.Lock()
        self.encoders = list_encoders()

    # 暫停：POSIX SIGSTOP；Windows NtSuspendProcess
    def _suspend(self, proc: subprocess.Popen, resume: bool) -> None:
        try:
            if platform.system() == "Windows":
                import ctypes
                handle = ctypes.windll.kernel32.OpenProcess(0x0800, False, proc.pid)
                fn = (ctypes.windll.ntdll.NtResumeProcess if resume
                      else ctypes.windll.ntdll.NtSuspendProcess)
                fn(handle)
                ctypes.windll.kernel32.CloseHandle(handle)
            else:
                os.kill(proc.pid, signal.SIGCONT if resume else signal.SIGSTOP)
        except Exception:
            pass

    def pause(self):
        self.paused.set()
        with self._lock:
            for p in self._procs.values():
                self._suspend(p, False)
        self.on_log("已暫停")

    def resume(self):
        self.paused.clear()
        with self._lock:
            for p in self._procs.values():
                self._suspend(p, True)
        self.on_log("已繼續")

    def cancel(self):
        self.cancelled.set()
        if self.paused.is_set():
            self.resume()
        with self._lock:
            for p in list(self._procs.values()):
                try:
                    p.terminate()
                except Exception:
                    pass
        self.on_log("正在取消…")

    def _state_path(self) -> Path:
        return self.out_dir / ".batchmedia_state.json"

    def _load_state(self) -> dict:
        try:
            return json.loads(self._state_path().read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save_state(self, state: dict) -> None:
        try:
            self.out_dir.mkdir(parents=True, exist_ok=True)
            self._state_path().write_text(
                json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass

    def run(self) -> dict:
        require_engine()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        state = self._load_state()
        parallel = max(1, min(4, self.jobs[0].settings.parallel if self.jobs else 1))
        reserved: set[str] = set()
        for i, job in enumerate(self.jobs):
            dst = output_path(job, self.out_dir, i + 1)
            try:
                if dst.resolve() == Path(job.src).resolve():
                    dst = dst.with_name(dst.stem + "_converted" + dst.suffix)
            except Exception:
                pass
            if job.settings.overwrite == "rename":
                cand, n = dst, 1
                while cand.exists() or str(cand) in reserved:
                    cand = dst.with_name(f"{dst.stem} ({n}){dst.suffix}")
                    n += 1
                dst = cand
            reserved.add(str(dst))
            job.reserved_dst = dst
        t0 = time.time()
        with ThreadPoolExecutor(max_workers=parallel) as pool:
            futs = {pool.submit(self._run_job, i, job, state): job
                    for i, job in enumerate(self.jobs)}
            for fut in as_completed(futs):
                try:
                    fut.result()
                except Exception as exc:  # 單檔失敗唔拖垮全批
                    job = futs[fut]
                    job.status, job.error = "失敗", str(exc)
                    self.on_update(job)
        self._save_state(state)
        done = [j for j in self.jobs if j.status == "完成"]
        failed = [j for j in self.jobs if j.status == "失敗"]
        skipped = [j for j in self.jobs if j.status in ("跳過", "取消")]
        report = {
            "total": len(self.jobs), "done": len(done), "failed": len(failed),
            "skipped": len(skipped),
            "in_bytes": sum(j.in_size for j in done),
            "out_bytes": sum(j.out_size for j in done),
            "saved_bytes": sum(j.in_size - j.out_size for j in done),
            "elapsed": round(time.time() - t0, 1),
            "failures": [{"src": j.src, "error": j.error} for j in failed],
        }
        self.on_log(f"完成：成功 {report['done']}、失敗 {report['failed']}、"
                    f"跳過 {report['skipped']}；節省 {fmt_size(max(0, report['saved_bytes']))}"
                    f"（{report['elapsed']} 秒）")
        if self.jobs and self.jobs[0].settings.record_history:
            record_history({
                "time": datetime.now().isoformat(timespec="seconds"),
                "kind": "convert", "tool": "convert",
                "inputs": [j.src for j in self.jobs],
                "output_dir": str(self.out_dir),
                "settings": self.jobs[0].settings.to_dict(),
                "done": report["done"], "failed": report["failed"],
                "outputs": [j.output for j in done]})
        return report

    def _run_job(self, index: int, job: Job, state: dict) -> None:
        s = job.settings
        if self.cancelled.is_set():
            job.status = "取消"; self.on_update(job); return
        while self.paused.is_set() and not self.cancelled.is_set():
            time.sleep(0.2)
        info = job.info or probe(job.src)
        job.info, job.in_size = info, info.size
        if info.error:
            job.status, job.error = "失敗", info.error
            self.on_update(job); return
        dst = getattr(job, 'reserved_dst', None) or output_path(job, self.out_dir, index + 1)
        # 中斷續跑：狀態檔記住已完成且輸出仍在
        key = f"{job.src}|{info.size}|{s.preset}|{s.container}|{s.vcodec}|{s.acodec}"
        if s.resume and state.get(key) and Path(state[key]).is_file() \
                and s.overwrite == "skip":
            job.status, job.output = "跳過", state[key]
            job.progress = 100.0
            self.on_update(job); return
        # 唔覆蓋原檔
        try:
            same = dst.resolve() == Path(job.src).resolve()
        except Exception:
            same = False
        if same:
            dst = dst.with_name(dst.stem + "_converted" + dst.suffix)
            job.notes.append("輸出同原檔同路徑，已自動改名保護原檔")
        if dst.exists():
            if s.overwrite == "skip":
                job.status, job.output, job.progress = "跳過", str(dst), 100.0
                self.on_update(job); return
            if s.overwrite == "rename":
                dst = _unique_path(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        job.output = str(dst)
        job.status = "轉換中"; job.progress = 0.0
        self.on_update(job)
        tmp = dst.with_name(dst.stem + ".part" + dst.suffix)
        if tmp.exists():
            tmp.unlink()
        ok, err = self._encode(job, info, tmp, force_cpu=s.vcodec in _HW_BAD)
        if ok and s.verify_output:
            good, vmsg = verify_output(tmp)
            job.notes.append(vmsg)
            if not good:
                ok, err = False, vmsg
        if not ok and not self.cancelled.is_set() and s.auto_retry:
            # 失敗自動重試一次：換安全參數（退回 CPU、關硬件加速、清自訂參數）
            if s.hwaccel != "off" and s.vcodec in HW_ENCODERS:
                _HW_BAD.add(s.vcodec)
            self.on_log(f"{Path(job.src).name}：失敗，換安全參數自動重試一次")
            job.notes.append("首次失敗，已換安全參數重試")
            backup = (s.hwaccel, s.extra_args, s.speed)
            s.hwaccel, s.extra_args = "off", ""
            if s.speed in ("ultrafast", "veryslow"):
                s.speed = "medium"
            if tmp.exists():
                tmp.unlink()
            ok, err = self._encode(job, info, tmp, force_cpu=True)
            if ok and s.verify_output:
                good, vmsg = verify_output(tmp)
                if not good:
                    ok, err = False, vmsg
            s.hwaccel, s.extra_args, s.speed = backup
        if self.cancelled.is_set():
            job.status = "取消"
            if tmp.exists():
                tmp.unlink()
            self.on_update(job); return
        if not ok:
            job.status, job.error = "失敗", err
            if tmp.exists():
                tmp.unlink()  # 失敗唔留爛檔
            self.on_update(job); return
        # 字幕抽出（附加 .srt）
        if s.subtitle_mode == "extract" and info.subtitle_streams:
            self._extract_subtitle(job, dst)
        os.replace(tmp, dst)
        job.out_size = dst.stat().st_size
        job.status, job.progress = "完成", 100.0
        state[key] = str(dst)
        self._save_state(state)
        self.on_update(job)

    def _extract_subtitle(self, job: Job, dst: Path) -> None:
        srt = dst.with_suffix(".srt")
        try:
            r = subprocess.run([FFMPEG, "-hide_banner", "-nostdin", "-y",
                                "-i", job.src, "-map", "0:s:0", str(srt)],
                               capture_output=True, text=True, timeout=300)
            if r.returncode == 0 and srt.exists():
                job.notes.append(f"字幕已抽出：{srt.name}")
            elif srt.exists():
                srt.unlink()
        except Exception:
            pass

    def _encode(self, job: Job, info: MediaInfo, tmp: Path,
                force_cpu: bool) -> tuple[bool, str]:
        s = job.settings
        passes = [1, 2] if s.target_mb > 0 and s.vcodec not in ("copy", "none") else [0]
        passlog = str(tmp.with_suffix("")) + "_passlog"
        for pass_no in passes:
            try:
                cmd, notes = build_command(s, job.src, str(tmp), info,
                                           self.encoders, pass_no, passlog,
                                           force_cpu=force_cpu)
            except (RuntimeError, ValueError) as exc:
                return False, str(exc)
            job.notes = list(dict.fromkeys(job.notes + notes))
            ok, err = self._run_ffmpeg(job, cmd, info, pass_no, len(passes))
            if not ok:
                for f in Path(passlog).parent.glob(Path(passlog).name + "*"):
                    try:
                        f.unlink()
                    except OSError:
                        pass
                return False, err
        for f in Path(passlog).parent.glob(Path(passlog).name + "*"):
            try:
                f.unlink()
            except OSError:
                pass
        if not tmp.exists() or tmp.stat().st_size == 0:
            return False, "輸出檔案為空"
        return True, ""

    def _run_ffmpeg(self, job: Job, cmd: list[str], info: MediaInfo,
                    pass_no: int, n_passes: int) -> tuple[bool, str]:
        s = job.settings
        start = parse_time(s.trim_start)
        end = parse_time(s.trim_end)
        total = (end - start) if end > start else max(0.0, info.duration - start)
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True,
                                encoding="utf-8", errors="replace")
        with self._lock:
            self._procs[id(job)] = proc
        err_lines: list[str] = []
        def drain_err():
            for line in proc.stderr:
                err_lines.append(line.rstrip())
                del err_lines[:-40]
        t = threading.Thread(target=drain_err, daemon=True)
        t.start()
        t0, last_update = time.time(), 0.0
        try:
            for line in proc.stdout:
                if self.cancelled.is_set():
                    proc.terminate()
                    break
                line = line.strip()
                if line.startswith("out_time_ms=") and total > 0:
                    try:
                        done_sec = int(line.split("=")[1]) / 1_000_000
                    except ValueError:
                        continue
                    frac = min(1.0, done_sec / total)
                    base = (pass_no - 1) / n_passes if pass_no else 0
                    job.progress = round((base + frac / n_passes) * 100, 1)
                    elapsed = time.time() - t0
                    if done_sec > 0.5 and elapsed > 0:
                        speed = done_sec / elapsed
                        job.speed = f"{speed:.1f}×"
                        remain = max(0.0, (total - done_sec) / speed) if speed else 0
                        job.eta = fmt_duration(remain)
                    if time.time() - last_update > 0.25:
                        last_update = time.time()
                        self.on_update(job)
            proc.wait()
        finally:
            with self._lock:
                self._procs.pop(id(job), None)
            for stream in (proc.stdout, proc.stderr):
                try:
                    stream.close()
                except Exception:
                    pass
        if self.cancelled.is_set():
            return False, "已取消"
        if proc.returncode != 0:
            tail = [l for l in err_lines if l and "frame=" not in l][-3:]
            return False, "；".join(tail) or f"FFmpeg 結束碼 {proc.returncode}"
        return True, ""

def watch_folder(folder: str, out_dir: str, settings: Settings,
                 interval: float = 5.0, stop: threading.Event | None = None,
                 on_log=None, max_rounds: int | None = None) -> dict:
    """監察資料夾：新檔案出現（大小穩定後）自動轉檔。"""
    log = on_log or print
    seen: dict[str, int] = {}
    rounds, total_done = 0, 0
    folder_p = Path(folder)
    while not (stop and stop.is_set()):
        rounds += 1
        ready = []
        for f in sorted(folder_p.rglob("*")):
            if f.is_file() and f.suffix.lower() in MEDIA_EXTS:
                size = f.stat().st_size
                if seen.get(str(f)) == size and size > 0:
                    ready.append(str(f))
                seen[str(f)] = size
        new = [f for f in ready if f not in getattr(watch_folder, "_done", set())]
        if new:
            watch_folder._done = getattr(watch_folder, "_done", set()) | set(new)
            jobs = [Job(src=f, settings=Settings.from_dict(settings.to_dict()))
                    for f in new]
            log(f"監察：發現 {len(new)} 個新檔案，開始轉檔")
            rep = BatchRunner(jobs, out_dir, on_log=log).run()
            total_done += rep["done"]
        if max_rounds and rounds >= max_rounds:
            break
        if stop:
            stop.wait(interval)
        else:
            time.sleep(interval)
    return {"done": total_done, "rounds": rounds}

# ---------------------------------------------------------------- v1.1.0 預檢／推薦／工具／歷史
TOOLS: dict[str, dict] = {
    "gif": dict(label="影片轉 GIF", desc="調色板兩遍 · 動圖", icon="🖼️"),
    "contact_sheet": dict(label="縮圖聯絡表", desc="抽幀一覽全片", icon="🧩"),
    "merge": dict(label="合併多個檔案", desc="同格式無損／自動統一", icon="🔗"),
    "split": dict(label="分割影片", desc="按時間段切開", icon="✂️"),
    "silence": dict(label="去靜音段", desc="剪走無聲位", icon="🔇"),
    "speed": dict(label="變速", desc="0.5x–2x 音畫同步", icon="⏩"),
    "watermark": dict(label="加水印／Logo", desc="位置透明度可調", icon="💧"),
    "audio_tracks": dict(label="音軌分軌匯出", desc="每條音軌一個檔", icon="🎚️"),
}
# v1.1.3：工具區分組兩列（唔刪功能，8 卡全保留，只係分組排版）
TOOL_GROUPS: list[tuple[str, list[str]]] = [
    ("✂️ 剪輯加工", ["merge", "split", "silence", "speed"]),
    ("🖼️ 圖片與音軌", ["gif", "contact_sheet", "watermark", "audio_tracks"]),
]

def suggested_parallel() -> int:
    """按 CPU 核心智能建議平行數（1–4）。"""
    cores = os.cpu_count() or 2
    if cores <= 2:
        return 1
    if cores <= 4:
        return 2
    if cores <= 8:
        return 3
    return 4

def _bitrate_bps(text: str, default: int = 192_000) -> int:
    m = re.match(r"([\d.]+)\s*([km]?)", (text or "").strip().lower())
    if not m:
        return default
    v = float(m.group(1))
    return int(v * (1_000_000 if m.group(2) == "m" else 1000 if m.group(2) == "k" else 1))

def estimate_output(info: MediaInfo, s: Settings) -> tuple[int, float]:
    """預計 (輸出 bytes, 編碼秒數)。啟發式估算，預檢用，唔保證準確。"""
    dur = info.duration or 0.0
    start, end = parse_time(s.trim_start), parse_time(s.trim_end)
    if end > start:
        dur = min(dur, end - start) if dur else end - start
    elif start:
        dur = max(0.0, dur - start)
    if s.speed_factor and s.speed_factor != 1.0:
        dur = dur / s.speed_factor
    if dur <= 0:
        return info.size, 0.0
    if s.target_mb > 0:
        est = int(s.target_mb * 1024 * 1024)
    elif s.vcodec == "copy" and s.acodec == "copy":
        est = int(info.size * (dur / info.duration if info.duration else 1))
    elif s.tool == "gif" or s.container == "gif":
        w = min(s.gif_width or 480, info.width or 480)
        h = int(w * (info.height or 270) / (info.width or 480))
        est = int(w * h * s.gif_fps * dur * 0.35)
    elif s.vcodec == "none" or info.is_audio_only:
        if s.acodec in ("flac", "alac"):
            bps = 800_000
        elif s.acodec == "pcm":
            bps = 1_411_200
        elif s.acodec == "copy":
            bps = int(info.size * 8 / info.duration) if info.duration else 192_000
        else:
            bps = _bitrate_bps(s.abitrate)
        est = int(bps * dur / 8)
    elif s.vcodec == "prores":
        est = int((info.width or 1920) * (info.height or 1080) * 1.1 * dur)
    elif s.vcodec in ("dnxhd", "dnxhr"):
        est = int(120_000_000 * dur / 8)
    else:
        w = min(s.width or info.width or 1280, info.width or s.width or 1280)
        h = min(s.height or info.height or 720, info.height or s.height or 720)
        fps = s.fps or info.fps or 25
        crf = effective_crf(s)
        crf = 20 if crf is None else crf
        # bits-per-pixel 隨 CRF 指數下降；編碼效率係數
        bpp = 0.22 * (0.82 ** max(0, crf - 18))
        eff = {"h264": 1.0, "hevc": 0.55, "av1": 0.42, "av1_aom": 0.42,
               "vp9": 0.5, "vp8": 0.8, "mpeg4": 1.5, "mpeg2": 2.2}.get(s.vcodec, 1.0)
        vbps = w * h * fps * bpp * eff
        if s.vbitrate:
            vbps = _bitrate_bps(s.vbitrate)
        abps = 0 if s.acodec == "none" else (
            800_000 if s.acodec in ("flac", "alac", "pcm")
            else _bitrate_bps(s.abitrate))
        est = int((vbps + abps) * dur / 8)
    # 編碼時間：以即時倍速估算
    if s.vcodec == "copy" or s.tool in ("merge", "audio_tracks"):
        rate = 60.0
    elif info.is_audio_only or s.vcodec == "none":
        rate = 40.0
    else:
        base = {"h264": 6.0, "hevc": 2.5, "av1": 0.7, "av1_aom": 0.35,
                "vp9": 1.2, "vp8": 3.0, "prores": 4.0, "dnxhr": 4.0}.get(s.vcodec, 3.0)
        pixels = (info.width or 1280) * (info.height or 720)
        rate = base * (1280 * 720 / max(pixels, 1)) ** 0.7
        if s.hwaccel != "off" and s.vcodec in HW_ENCODERS:
            rate *= 2.2
        rate = max(0.15, min(rate, 30.0))
    return max(1024, est), round(dur / rate, 1) if rate else dur

def file_fingerprint(path: str | Path, mode: str = "sample") -> str:
    p = Path(path)
    size = p.stat().st_size
    h = hashlib.sha256()
    h.update(str(size).encode())
    with p.open("rb") as f:
        if mode == "full" or size <= 3 * 65536:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        else:
            for pos in (0, size // 2 - 32768, size - 65536):
                f.seek(max(0, pos))
                h.update(f.read(65536))
    return h.hexdigest()

def find_duplicates(paths: list[str], mode: str = "sample") -> list[dict]:
    """回傳 [{fingerprint, files:[...]}]，只列有重複嘅組。"""
    if mode == "off":
        return []
    groups: dict[str, list[str]] = {}
    by_size: dict[int, list[str]] = {}
    for raw in paths:
        try:
            by_size.setdefault(Path(raw).stat().st_size, []).append(raw)
        except OSError:
            continue
    for size, same in by_size.items():
        if len(same) < 2:
            continue
        for raw in same:
            try:
                groups.setdefault(file_fingerprint(raw, mode), []).append(raw)
            except OSError:
                continue
    return [{"fingerprint": k, "files": v} for k, v in groups.items() if len(v) > 1]

def recommend_preset(info: MediaInfo) -> tuple[str, str]:
    """按輸入檔案推薦預設，附白話理由。"""
    if info.error:
        return "universal_mp4", "檔案讀取有問題，先用通用 MP4 試轉"
    if info.is_audio_only:
        if info.acodec in ("flac", "alac", "pcm_s16le", "pcm_s24le"):
            return "audio_flac", f"來源係無損音訊（{info.acodec}），轉 FLAC 保留音質又慳位"
        return "audio_mp3", f"純音檔（{info.acodec}），MP3 最通用"
    if info.vcodec == "prores":
        return "prores", "來源係 ProRes 剪輯格式，保留 ProRes 唔損失畫質"
    if info.hdr:
        return "hevc_small", "偵測到 HDR，HEVC 保留 HDR 資訊兼慳一半空間"
    if info.interlaced:
        return "universal_mp4", "偵測到交錯畫面，通用 MP4 加交錯還原會流暢好多（進階模式開）"
    if (info.width or 0) >= 3840:
        return "hevc_small", f"{info.width}×{info.height} 4K 檔案大，HEVC 慳一半空間畫質差唔多"
    if (info.height or 0) <= 480 and info.size < 50 * 1024 * 1024:
        return "whatsapp", f"細畫面 {info.width}×{info.height}，WhatsApp 預設傳送最快"
    if info.duration and info.size / info.duration > 3_000_000:
        return "hevc_small", "來源位元率好高，HEVC 可以大幅縮細檔案"
    if len(info.audio_streams) > 1 or info.subtitle_streams:
        return "mkv_copy", "有多音軌／字幕，MKV 無損複製原畫原聲保留全部軌道"
    return "universal_mp4", f"{info.width}×{info.height} {info.vcodec}，通用 MP4 任何裝置都播到"

def preflight(paths: list[str], s: Settings, out_dir: str,
              check_black_bars: bool = True) -> dict:
    """轉換前預檢：逐檔估大小/時間/提示、全批總計、磁碟空間、重複檔案。"""
    files = collect_files(paths, recursive=True)
    rows, warnings = [], []
    total_est, total_time = 0, 0.0
    for src, _rel in files:
        info = probe(src)
        preset, reason = recommend_preset(info)
        row = {"src": src, "name": Path(src).name, "size": info.size,
               "duration": info.duration, "width": info.width,
               "height": info.height, "vcodec": info.vcodec,
               "acodec": info.acodec, "error": info.error,
               "recommended": preset, "reason": reason, "hints": []}
        if info.error:
            row["hints"].append(f"⚠️ {info.error}")
            row["est_bytes"], row["est_seconds"] = 0, 0.0
        else:
            est, secs = estimate_output(info, s)
            row["est_bytes"], row["est_seconds"] = est, secs
            total_est += est
            total_time += secs
            if info.interlaced:
                row["hints"].append("交錯畫面：建議開交錯還原（流暢優先）")
            if info.hdr:
                row["hints"].append("HDR 來源：電視以外裝置建議開 HDR 轉 SDR")
            if check_black_bars and info.video_streams and info.duration >= 1:
                crop = detect_crop(FFMPEG, src, info.duration)
                if crop:
                    cw, ch = (int(x) for x in crop.split(":")[:2])
                    if cw < info.width - 8 or ch < info.height - 8:
                        row["hints"].append(f"偵測到黑邊（有效畫面 {cw}×{ch}）：可開自動去黑邊")
                        row["black_bars"] = crop
        rows.append(row)
    parallel = max(1, min(4, s.parallel or suggested_parallel()))
    wall_time = total_time / parallel
    out_p = Path(out_dir).expanduser()
    probe_dir = out_p
    while not probe_dir.exists() and probe_dir.parent != probe_dir:
        probe_dir = probe_dir.parent
    try:
        free = shutil.disk_usage(probe_dir).free
    except OSError:
        free = 0
    space_ok = free == 0 or free > total_est * 1.1
    if not space_ok:
        warnings.append(f"磁碟空間可能唔夠：需要約 {fmt_size(total_est)}，"
                        f"輸出位置只剩 {fmt_size(free)}")
    dupes = find_duplicates([r["src"] for r in rows], s.duplicate_check)
    for d in dupes:
        warnings.append("重複檔案：" + "、".join(Path(f).name for f in d["files"])
                        + "（建議跳過其中一份）")
    bad = sum(1 for r in rows if r["error"])
    plain = (f"共 {len(rows)} 個檔案，預計輸出約 {fmt_size(total_est)}，"
             f"約需 {fmt_duration(wall_time)}"
             + ("，空間足夠 ✅" if space_ok else "，⚠️ 空間可能唔夠")
             + (f"，{bad} 個檔案讀取有問題" if bad else "")
             + (f"，{len(dupes)} 組重複檔案" if dupes else "") + "。")
    lines = [plain, f"輸出位置可用空間：{fmt_size(free)}（平行 {parallel} 個任務）"]
    for r in rows:
        lines.append(f"- {r['name']}：{fmt_size(r['size'])} → 約 {fmt_size(r['est_bytes'])}，"
                     f"約 {fmt_duration(r['est_seconds'])}；推薦 {r['recommended']}（{r['reason']}）"
                     + ("；" + "；".join(r["hints"]) if r["hints"] else ""))
    lines += [f"⚠️ {w}" for w in warnings]
    return {"files": rows, "total_est_bytes": total_est,
            "total_est_seconds": round(wall_time, 1), "free_bytes": free,
            "space_ok": space_ok, "duplicates": dupes, "warnings": warnings,
            "plain": plain, "report": "\n".join(lines)}

def verify_output(path: str | Path) -> tuple[bool, str]:
    """輸出完整性驗證：ffprobe 有軌 + 解碼抽查頭 2 秒無錯誤。"""
    p = Path(path)
    if not p.is_file() or p.stat().st_size == 0:
        return False, "輸出檔案不存在或為空"
    if p.suffix.lower() in (".gif", ".jpg", ".jpeg", ".png", ".webp"):
        r = subprocess.run([FFPROBE, "-v", "error", "-show_streams", "-of", "json",
                            str(p)], capture_output=True, text=True, timeout=60)
        try:
            streams = json.loads(r.stdout or "{}").get("streams", [])
        except Exception:
            streams = []
        return (bool(streams), "圖片驗證通過" if streams else "圖片無法讀取")
    info = probe(p)
    if info.error or (not info.video_streams and not info.audio_streams):
        return False, f"ffprobe 驗證失敗：{info.error or '無軌道'}"
    r = subprocess.run([FFMPEG, "-hide_banner", "-nostdin", "-v", "error",
                        "-i", str(p), "-t", "2", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0 or r.stderr.strip():
        return False, f"解碼抽查失敗：{r.stderr.strip()[:200]}"
    return True, "ffprobe + 解碼抽查通過"

def trial_preview(src: str, s: Settings, out_dir: str,
                  seconds: float = 10.0) -> dict:
    """10 秒試轉預覽：唔影響正式佇列，回傳試片大小同全片預估。"""
    info = probe(src)
    if info.error:
        raise RuntimeError(info.error)
    ps = Settings.from_dict(s.to_dict())
    ps.record_history = False
    start = max(0.0, min(info.duration * 0.1, max(0.0, info.duration - seconds)))
    ps.trim_start = f"{start:.2f}"
    ps.trim_end = f"{start + min(seconds, info.duration or seconds):.2f}"
    ps.name_template = "{name}_試轉預覽"
    ps.overwrite = "overwrite"
    job = Job(src=src, settings=ps, info=info)
    report = BatchRunner([job], out_dir).run()
    if report["done"] != 1:
        raise RuntimeError(job.error or "試轉失敗")
    trial_dur = max(0.1, parse_time(ps.trim_end) - start)
    full_est = int(job.out_size * (info.duration / trial_dur)) if info.duration else job.out_size
    return {"preview": job.output, "preview_bytes": job.out_size,
            "trial_seconds": round(trial_dur, 1),
            "estimated_full_bytes": full_est,
            "plain": f"試轉 {trial_dur:.0f} 秒用咗 {fmt_size(job.out_size)}，"
                     f"全片預計約 {fmt_size(full_est)}（原檔 {fmt_size(info.size)}）"}

# ---- 歷史紀錄與設定匯入匯出
def history_path() -> Path:
    override = os.environ.get("BATCHMEDIA_HISTORY")
    if override:
        return Path(override)
    return Path.home() / ".batchmedia_pro" / "history.json"

def load_history(limit: int = 50) -> list[dict]:
    try:
        data = json.loads(history_path().read_text(encoding="utf-8"))
        return data[-limit:][::-1] if isinstance(data, list) else []
    except Exception:
        return []

def record_history(entry: dict) -> None:
    try:
        path = history_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        data = []
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                data = []
        data.append(entry)
        path.write_text(json.dumps(data[-200:], ensure_ascii=False, indent=1),
                        encoding="utf-8")
    except Exception:
        pass

def export_settings(s: Settings, path: str) -> str:
    Path(path).write_text(json.dumps(s.to_dict(), ensure_ascii=False, indent=1),
                          encoding="utf-8")
    return path

def import_settings(path: str) -> Settings:
    return Settings.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

# ---- 新工具引擎
def _run_simple(cmd: list[str], timeout: int = 1800) -> tuple[bool, str]:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        tail = [l for l in r.stderr.splitlines() if l.strip()][-3:]
        return False, "；".join(tail) or f"FFmpeg 結束碼 {r.returncode}"
    return True, ""

def _tool_dst(src: str, out_dir: str, suffix: str, ext: str) -> Path:
    out = Path(out_dir).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    return _unique_path(out / f"{Path(src).stem}{suffix}.{ext}")

def make_gif(src: str, out_dir: str, s: Settings) -> dict:
    require_engine()
    dst = _tool_dst(src, out_dir, "_動圖", "gif")
    start = parse_time(s.trim_start)
    dur = ""
    end = parse_time(s.trim_end)
    vf = f"fps={s.gif_fps},scale={s.gif_width}:-2:flags=lanczos"
    cmd = [FFMPEG, "-hide_banner", "-nostdin", "-y"]
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", src]
    if end > start:
        cmd += ["-t", f"{end - start:.3f}"]
    cmd += ["-filter_complex",
            f"[0:v]{vf},split[a][b];[a]palettegen=max_colors=256[p];"
            f"[b][p]paletteuse=dither=bayer:bayer_scale=3",
            "-loop", "0", str(dst)]
    ok, err = _run_simple(cmd)
    if not ok:
        raise RuntimeError(err)
    good, msg = verify_output(dst)
    return {"outputs": [str(dst)], "verified": good, "note": msg,
            "bytes": dst.stat().st_size}

def contact_sheet(src: str, out_dir: str, s: Settings) -> dict:
    require_engine()
    info = probe(src)
    if info.error or not info.video_streams:
        raise RuntimeError(info.error or "來源冇影片軌")
    dst = _tool_dst(src, out_dir, "_聯絡表", "jpg")
    total = s.sheet_cols * s.sheet_rows
    rate = total / max(info.duration, 1.0)
    vf = (f"fps={rate:.6f},scale={s.sheet_width}:-2:flags=lanczos,"
          f"tile={s.sheet_cols}x{s.sheet_rows}:margin=4:padding=4")
    cmd = [FFMPEG, "-hide_banner", "-nostdin", "-y", "-i", src,
           "-vf", vf, "-frames:v", "1", "-q:v", "3", str(dst)]
    ok, err = _run_simple(cmd)
    if not ok:
        raise RuntimeError(err)
    good, msg = verify_output(dst)
    return {"outputs": [str(dst)], "verified": good, "note": msg,
            "frames": total, "bytes": dst.stat().st_size}

def merge_media(inputs: list[str], out_dir: str, s: Settings) -> dict:
    require_engine()
    if len(inputs) < 2:
        raise ValueError("合併至少需要 2 個檔案")
    infos = [probe(f) for f in inputs]
    for f, info in zip(inputs, infos):
        if info.error:
            raise RuntimeError(f"{Path(f).name}：{info.error}")
    audio_only = all(i.is_audio_only for i in infos)
    out = Path(out_dir).expanduser(); out.mkdir(parents=True, exist_ok=True)
    ext = "m4a" if audio_only else (s.container if s.container in
                                    ("mp4", "mkv", "mov", "webm") else "mp4")
    dst = _unique_path(out / f"合併_{Path(inputs[0]).stem}_等{len(inputs)}個.{ext}")
    same = (len({i.vcodec for i in infos}) == 1
            and len({i.acodec for i in infos}) == 1
            and len({(i.width, i.height) for i in infos}) == 1
            and len({Path(f).suffix.lower() for f in inputs}) == 1)
    if same:
        list_file = out / ".merge_list.txt"
        list_file.write_text("".join(
            "file '" + str(Path(f).resolve()).replace("'", "'\\''") + "'\n"
            for f in inputs), encoding="utf-8")
        try:
            ok, err = _run_simple([FFMPEG, "-hide_banner", "-nostdin", "-y",
                                   "-f", "concat", "-safe", "0", "-i",
                                   str(list_file), "-c", "copy", str(dst)])
        finally:
            list_file.unlink(missing_ok=True)
        mode = "同格式無損合併（stream copy）"
        if not ok:
            same = False  # 退回統一轉碼
    if not same:
        mode = "格式唔同，自動統一轉碼合併"
        cmd = [FFMPEG, "-hide_banner", "-nostdin", "-y"]
        for f in inputs:
            cmd += ["-i", f]
        n = len(inputs)
        if audio_only:
            parts = "".join(f"[{i}:a]aresample=48000[a{i}];" for i in range(n))
            parts += "".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[outa]"
            cmd += ["-filter_complex", parts, "-map", "[outa]",
                    "-c:a", "aac", "-b:a", "192k", str(dst)]
        else:
            w = max(i.width for i in infos) or 1280
            h = max(i.height for i in infos) or 720
            w, h = w - w % 2, h - h % 2
            parts = ""
            for i, info in enumerate(infos):
                parts += (f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,"
                          f"format=yuv420p[v{i}];")
                if info.audio_streams:
                    parts += f"[{i}:a]aresample=48000[a{i}];"
                else:
                    parts += f"anullsrc=r=48000:cl=stereo,atrim=0:{info.duration or 1}[a{i}];"
            parts += "".join(f"[v{i}][a{i}]" for i in range(n))
            parts += f"concat=n={n}:v=1:a=1[outv][outa]"
            cmd += ["-filter_complex", parts, "-map", "[outv]", "-map", "[outa]",
                    "-c:v", "libx264", "-crf", "20", "-preset", "medium",
                    "-c:a", "aac", "-b:a", "192k", str(dst)]
        ok, err = _run_simple(cmd)
        if not ok:
            raise RuntimeError(err)
    good, msg = verify_output(dst)
    return {"outputs": [str(dst)], "verified": good, "note": f"{mode}；{msg}",
            "duration": probe(dst).duration, "bytes": dst.stat().st_size}

def split_media(src: str, out_dir: str, s: Settings) -> dict:
    require_engine()
    info = probe(src)
    if info.error:
        raise RuntimeError(info.error)
    seg = max(1.0, float(s.split_seconds or 60))
    out = Path(out_dir).expanduser(); out.mkdir(parents=True, exist_ok=True)
    stem = Path(src).stem
    if info.is_audio_only:
        ext, codec = "m4a", ["-c:a", "aac", "-b:a", "192k"]
        pattern = out / f"{stem}_段%03d.{ext}"
        cmd = [FFMPEG, "-hide_banner", "-nostdin", "-y", "-i", src] + codec + [
            "-f", "segment", "-segment_time", str(seg),
            "-reset_timestamps", "1", str(pattern)]
    else:
        pattern = out / f"{stem}_段%03d.mp4"
        cmd = [FFMPEG, "-hide_banner", "-nostdin", "-y", "-i", src,
               "-c:v", "libx264", "-crf", "20", "-preset", "medium",
               "-force_key_frames", f"expr:gte(t,n_forced*{seg})",
               "-c:a", "aac", "-b:a", "192k",
               "-f", "segment", "-segment_time", str(seg),
               "-reset_timestamps", "1", str(pattern)]
    ok, err = _run_simple(cmd)
    if not ok:
        raise RuntimeError(err)
    outputs = sorted(str(p) for p in out.glob(f"{stem}_段*.{pattern.suffix[1:]}"))
    if not outputs:
        raise RuntimeError("分割後搵唔到輸出檔")
    verified = all(verify_output(p)[0] for p in outputs)
    return {"outputs": outputs, "verified": verified,
            "note": f"每段約 {seg:g} 秒，共 {len(outputs)} 段"}

def _silence_segments(src: str, info: MediaInfo, s: Settings) -> list[tuple[float, float]]:
    r = subprocess.run([FFMPEG, "-hide_banner", "-nostdin", "-i", src,
                        "-af", f"silencedetect=noise={s.silence_threshold}"
                               f":d={s.silence_duration}",
                        "-f", "null", "-"],
                       capture_output=True, text=True, timeout=600)
    events = []
    for m in re.finditer(r"silence_(start|end): ([\d.]+)", r.stderr):
        events.append((m.group(1), float(m.group(2))))
    silences, cur = [], None
    for kind, t in events:
        if kind == "start":
            cur = t
        elif cur is not None:
            silences.append((cur, t)); cur = None
    if cur is not None:
        silences.append((cur, info.duration))
    keep, pos = [], 0.0
    for a, b in silences:
        if a - pos > 0.05:
            keep.append((pos, a))
        pos = max(pos, b)
    if info.duration - pos > 0.05:
        keep.append((pos, info.duration))
    return keep

def remove_silence(src: str, out_dir: str, s: Settings) -> dict:
    require_engine()
    info = probe(src)
    if info.error:
        raise RuntimeError(info.error)
    keep = _silence_segments(src, info, s)
    if not keep:
        raise RuntimeError("全段都係靜音，冇內容可保留")
    ext = "m4a" if info.is_audio_only else "mp4"
    dst = _tool_dst(src, out_dir, "_去靜音", ext)
    n = len(keep)
    if info.is_audio_only:
        parts = "".join(f"[0:a]atrim={a}:{b},asetpts=PTS-STARTPTS[a{i}];"
                        for i, (a, b) in enumerate(keep))
        parts += "".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[outa]"
        cmd = [FFMPEG, "-hide_banner", "-nostdin", "-y", "-i", src,
               "-filter_complex", parts, "-map", "[outa]",
               "-c:a", "aac", "-b:a", "192k", str(dst)]
    else:
        parts = ""
        for i, (a, b) in enumerate(keep):
            parts += f"[0:v]trim={a}:{b},setpts=PTS-STARTPTS[v{i}];"
            parts += (f"[0:a]atrim={a}:{b},asetpts=PTS-STARTPTS[a{i}];"
                      if info.audio_streams else
                      f"anullsrc=r=48000:cl=stereo,atrim=0:{b-a}[a{i}];")
        parts += "".join(f"[v{i}][a{i}]" for i in range(n))
        parts += f"concat=n={n}:v=1:a=1[outv][outa]"
        cmd = [FFMPEG, "-hide_banner", "-nostdin", "-y", "-i", src,
               "-filter_complex", parts, "-map", "[outv]", "-map", "[outa]",
               "-c:v", "libx264", "-crf", "20", "-preset", "medium",
               "-c:a", "aac", "-b:a", "192k", str(dst)]
    ok, err = _run_simple(cmd)
    if not ok:
        raise RuntimeError(err)
    good, msg = verify_output(dst)
    return {"outputs": [str(dst)], "verified": good,
            "note": f"保留 {n} 段有聲內容；{msg}",
            "duration": probe(dst).duration, "kept_segments": n}

def change_speed(src: str, out_dir: str, s: Settings) -> dict:
    require_engine()
    factor = float(s.speed_factor or 1.0)
    if not 0.5 <= factor <= 2.0:
        raise ValueError("變速範圍係 0.5x–2x")
    info = probe(src)
    if info.error:
        raise RuntimeError(info.error)
    ext = "m4a" if info.is_audio_only else "mp4"
    dst = _tool_dst(src, out_dir, f"_{factor:g}x", ext)
    if info.is_audio_only:
        cmd = [FFMPEG, "-hide_banner", "-nostdin", "-y", "-i", src,
               "-filter:a", f"atempo={factor}", "-vn",
               "-c:a", "aac", "-b:a", "192k", str(dst)]
    else:
        cmd = [FFMPEG, "-hide_banner", "-nostdin", "-y", "-i", src,
               "-filter_complex",
               f"[0:v]setpts=PTS/{factor}[v];[0:a]atempo={factor}[a]"
               if info.audio_streams else f"[0:v]setpts=PTS/{factor}[v]",
               "-map", "[v]"]
        if info.audio_streams:
            cmd += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
        cmd += ["-c:v", "libx264", "-crf", "20", "-preset", "medium", str(dst)]
    ok, err = _run_simple(cmd)
    if not ok:
        raise RuntimeError(err)
    good, msg = verify_output(dst)
    return {"outputs": [str(dst)], "verified": good, "note": msg,
            "duration": probe(dst).duration}

def add_watermark(src: str, out_dir: str, s: Settings) -> dict:
    require_engine()
    if not s.watermark_path or not Path(s.watermark_path).is_file():
        raise ValueError("請先揀水印／Logo 圖檔")
    info = probe(src)
    if info.error or not info.video_streams:
        raise RuntimeError(info.error or "來源冇影片軌")
    dst = _tool_dst(src, out_dir, "_水印", "mp4")
    pos = {"top-left": "10:10", "top-right": "W-w-10:10",
           "bottom-left": "10:H-h-10", "bottom-right": "W-w-10:H-h-10",
           "center": "(W-w)/2:(H-h)/2"}.get(s.watermark_pos, "W-w-10:H-h-10")
    scale = max(0.02, min(1.0, float(s.watermark_scale or 0.2)))
    opacity = max(0.0, min(1.0, float(s.watermark_opacity)))
    fc = (f"[1:v]scale=iw*{scale}:-1,format=rgba,"
          f"colorchannelmixer=aa={opacity}[wm];[0:v][wm]overlay={pos}[v]")
    cmd = [FFMPEG, "-hide_banner", "-nostdin", "-y", "-i", src,
           "-i", s.watermark_path, "-filter_complex", fc, "-map", "[v]"]
    if info.audio_streams:
        cmd += ["-map", "0:a:0", "-c:a", "copy"]
    cmd += ["-c:v", "libx264", "-crf", "20", "-preset", "medium", str(dst)]
    ok, err = _run_simple(cmd)
    if not ok:
        raise RuntimeError(err)
    good, msg = verify_output(dst)
    return {"outputs": [str(dst)], "verified": good, "note": msg}

def split_audio_tracks(src: str, out_dir: str, s: Settings) -> dict:
    require_engine()
    info = probe(src)
    if info.error or not info.audio_streams:
        raise RuntimeError(info.error or "來源冇音軌")
    out = Path(out_dir).expanduser(); out.mkdir(parents=True, exist_ok=True)
    ext_by_codec = {"aac": "m4a", "mp3": "mp3", "flac": "flac",
                    "opus": "opus", "vorbis": "ogg", "pcm_s16le": "wav"}
    outputs = []
    for i, stream in enumerate(info.audio_streams):
        lang = stream.get("lang") or f"track{i+1}"
        ext = ext_by_codec.get(stream.get("codec", ""), "m4a")
        dst = _unique_path(out / f"{Path(src).stem}_音軌{i+1}_{lang}.{ext}")
        ok, _err = _run_simple([FFMPEG, "-hide_banner", "-nostdin", "-y",
                                "-i", src, "-map", f"0:a:{i}", "-vn",
                                "-c:a", "copy", str(dst)])
        if not ok:  # copy 唔入容器就轉 AAC
            dst = _unique_path(out / f"{Path(src).stem}_音軌{i+1}_{lang}.m4a")
            ok, err = _run_simple([FFMPEG, "-hide_banner", "-nostdin", "-y",
                                   "-i", src, "-map", f"0:a:{i}", "-vn",
                                   "-c:a", "aac", "-b:a", "192k", str(dst)])
            if not ok:
                raise RuntimeError(err)
        outputs.append(str(dst))
    verified = all(verify_output(p)[0] for p in outputs)
    return {"outputs": outputs, "verified": verified,
            "note": f"共匯出 {len(outputs)} 條音軌"}

def run_tool(tool: str, inputs: list[str], out_dir: str, s: Settings) -> dict:
    """工具統一入口（GUI 工具卡 + CLI 共用），完成自動記歷史。"""
    s = Settings.from_dict(s.to_dict())
    s.tool = tool
    if tool == "merge":
        result = merge_media(inputs, out_dir, s)
        results = [result]
    else:
        fn = {"gif": make_gif, "contact_sheet": contact_sheet,
              "split": split_media, "silence": remove_silence,
              "speed": change_speed, "watermark": add_watermark,
              "audio_tracks": split_audio_tracks}.get(tool)
        if fn is None:
            raise ValueError(f"未知工具：{tool}（可用：{', '.join(TOOLS)}）")
        results = [fn(f, out_dir, s) for f in inputs]
        result = {"outputs": [o for r in results for o in r["outputs"]],
                  "verified": all(r.get("verified") for r in results),
                  "note": "；".join(r.get("note", "") for r in results)}
    if s.record_history:
        record_history({
            "time": datetime.now().isoformat(timespec="seconds"),
            "kind": "tool", "tool": tool, "inputs": inputs,
            "output_dir": out_dir, "settings": s.to_dict(),
            "done": len(result["outputs"]), "failed": 0,
            "outputs": result["outputs"]})
    return result

# ---------------------------------------------------------------- 多語言
I18N = {
    "zh-Hant": dict(add_files="加入檔案", add_folder="加入資料夾", clear="清除",
        start="▶ 開始轉檔", pause="⏸ 暫停", resume="▶ 繼續", cancel="■ 取消",
        normal="普通模式", advanced="進階模式", output="輸出資料夾",
        quality="畫質", preset="揀用途（一按即用）", files="檔案清單",
        browse="瀏覽…", ready="準備好：加入檔案，揀用途，按開始。",
        subfolder="包含子資料夾", keep_structure="保留資料夾結構",
        search_presets="🔍 搜尋用途", group_recent="最近使用", group_common="常用",
        group_archive_edit="收藏／剪輯", group_extract_audio="抽音訊",
        group_audio_convert="音檔轉檔", group_all="全部",
        no_preset_found="搵唔到呢個用途，試下打 MP3、手機或 YouTube。",
        no_recent="未有最近使用紀錄，先揀下面常用用途啦。",
        preset_hint="常用先行，其餘分組收起，搜尋即刻搵到全部"),
    "zh-Hans": dict(add_files="添加文件", add_folder="添加文件夹", clear="清除",
        start="▶ 开始转档", pause="⏸ 暂停", resume="▶ 继续", cancel="■ 取消",
        normal="普通模式", advanced="进阶模式", output="输出文件夹",
        quality="画质", preset="选用途（一按即用）", files="文件清单",
        browse="浏览…", ready="准备好：添加文件，选用途，按开始。",
        subfolder="包含子文件夹", keep_structure="保留文件夹结构",
        search_presets="🔍 搜索用途", group_recent="最近使用", group_common="常用",
        group_archive_edit="收藏／剪辑", group_extract_audio="抽音频",
        group_audio_convert="音频转换", group_all="全部",
        no_preset_found="找不到这个用途，试试输入 MP3、手机或 YouTube。",
        no_recent="还没有最近使用记录，先选下面的常用用途吧。",
        preset_hint="常用先行，其余分组收起，搜索即刻找到全部"),
    "en": dict(add_files="Add Files", add_folder="Add Folder", clear="Clear",
        start="▶ Start", pause="⏸ Pause", resume="▶ Resume", cancel="■ Cancel",
        normal="Normal", advanced="Advanced", output="Output folder",
        quality="Quality", preset="Choose a purpose", files="Files",
        browse="Browse…", ready="Ready: add files, pick a preset, press Start.",
        subfolder="Include subfolders", keep_structure="Keep folder structure",
        search_presets="🔍 Search", group_recent="Recent", group_common="Common",
        group_archive_edit="Archive / Edit", group_extract_audio="Extract audio",
        group_audio_convert="Audio convert", group_all="All",
        no_preset_found="No match — try MP3, phone or YouTube.",
        no_recent="No recent presets yet — pick a common one below.",
        preset_hint="Common first; the rest are grouped or one search away"),
}

# ---------------------------------------------------------------- CLI
def _print_presets() -> None:
    for name, p in PRESETS.items():
        print(f"{name:16s} {p['icon']} {p['label']} — {p['desc']} "
              f"[{p['container']}/{p['vcodec']}+{p['acodec']}]")

def _print_codecs() -> None:
    enc = list_encoders()
    avail = codec_availability()
    print(ffmpeg_version())
    print(f"本機 FFmpeg 共 {len(enc)} 個可用 encoders（動態偵測，有咩先列咩）\n")
    print("常用影片編碼：")
    for k, label in VIDEO_LABELS.items():
        got = avail["video"].get(k)
        print(f"  {label:28s} {'✓ ' + got if got else '✗ 本機未包含'}")
    print("常用音訊編碼：")
    for k, label in AUDIO_LABELS.items():
        got = avail["audio"].get(k)
        print(f"  {label:28s} {'✓ ' + got if got else '✗ 本機未包含'}")
    print("硬件加速：")
    for k, got in avail["hw"].items():
        print(f"  {k:28s} {'✓ ' + got if got else '✗ 本機未包含'}")
    print("\n全部可用編碼（進階模式自訂編碼欄可用）：")
    for kind, title in (("V", "影片"), ("A", "音訊"), ("S", "字幕")):
        names = sorted(n for n, e in enc.items() if e["type"] == kind)
        print(f"  {title}（{len(names)}）：{', '.join(names)}")

def cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="batch_media.py",
        description=f"{APP_NAME} v{VERSION} 批量影音轉檔（無參數開 GUI）")
    parser.add_argument("--version", action="store_true")
    parser.add_argument("--list-presets", action="store_true")
    parser.add_argument("--list-codecs", action="store_true")
    parser.add_argument("--probe", metavar="檔案")
    sub = parser.add_subparsers(dest="cmd")
    for name, help_text in (("convert", "批量轉檔"), ("watch", "監察資料夾自動轉檔")):
        sp = sub.add_parser(name, help=help_text)
        sp.add_argument("inputs", nargs="*", help="檔案或資料夾")
        sp.add_argument("--preset", default="universal_mp4")
        sp.add_argument("--output", "-o", default="")
        sp.add_argument("--recursive", action="store_true", default=True)
        sp.add_argument("--no-recursive", dest="recursive", action="store_false")
        sp.add_argument("--parallel", type=int, default=1)
        sp.add_argument("--overwrite", choices=["skip", "rename", "overwrite"],
                        default="rename")
        sp.add_argument("--quality", choices=list(QUALITY_LABELS), default="balanced")
        sp.add_argument("--container")
        sp.add_argument("--vcodec")
        sp.add_argument("--acodec")
        sp.add_argument("--crf", type=int)
        sp.add_argument("--target-mb", type=float, default=0.0)
        sp.add_argument("--keep-structure", action="store_true")
        sp.add_argument("--name-template", default="{name}")
        sp.add_argument("--loudnorm", action="store_true")
        sp.add_argument("--deinterlace", action="store_true")
        sp.add_argument("--subtitle", choices=["keep", "burn", "extract", "none"],
                        default="keep")
        sp.add_argument("--hwaccel", default="auto")
        sp.add_argument("--trim-start", default="")
        sp.add_argument("--trim-end", default="")
        sp.add_argument("--extra-args", default="")
        sp.add_argument("--dry-run", action="store_true",
                        help="只做轉換前預檢，唔轉檔")
        sp.add_argument("--skip-duplicates", action="store_true",
                        help="重複檔案只轉第一份")
        sp.add_argument("--speed-factor", type=float, default=1.0)
        sp.add_argument("--watermark", default="")
    for name, help_text in (("gif", "影片轉 GIF"), ("contact-sheet", "縮圖聯絡表"),
                            ("merge", "合併多個檔案"), ("split", "分割影片"),
                            ("silence", "去靜音段"), ("speed", "變速 0.5x-2x"),
                            ("watermark", "加水印/Logo"),
                            ("audio-tracks", "音軌分軌匯出"),
                            ("preview", "10 秒試轉預覽")):
        sp = sub.add_parser(name, help=help_text)
        sp.add_argument("inputs", nargs="*")
        sp.add_argument("--output", "-o", default="")
        sp.add_argument("--preset", default="universal_mp4")
        sp.add_argument("--factor", type=float, default=1.5)
        sp.add_argument("--seconds", type=float, default=60.0)
        sp.add_argument("--logo", default="")
        sp.add_argument("--position", default="bottom-right")
        sp.add_argument("--opacity", type=float, default=0.8)
        sp.add_argument("--scale", type=float, default=0.2)
        sp.add_argument("--gif-fps", type=int, default=12)
        sp.add_argument("--gif-width", type=int, default=480)
        sp.add_argument("--cols", type=int, default=4)
        sp.add_argument("--rows", type=int, default=4)
    hp = sub.add_parser("history", help="最近批量任務紀錄")
    hp.add_argument("--limit", type=int, default=20)
    args = parser.parse_args(argv)
    if args.version:
        print(f"{APP_NAME} v{VERSION}")
        print(ffmpeg_version())
        return 0
    try:
        if args.list_presets:
            _print_presets(); return 0
        if args.list_codecs:
            _print_codecs(); return 0
        if args.probe:
            info = probe(args.probe)
            print(json.dumps(asdict(info), ensure_ascii=False, indent=1))
            return 0 if not info.error else 1
    except RuntimeError as exc:
        print(f"錯誤：{exc}", file=sys.stderr); return 2
    if args.cmd == "history":
        for e in load_history(args.limit):
            print(f"{e.get('time','')} [{e.get('tool','convert')}] "
                  f"成功 {e.get('done',0)}／失敗 {e.get('failed',0)} "
                  f"→ {e.get('output_dir','')}（{len(e.get('inputs',[]))} 個輸入）")
        return 0
    tool_cmds = {"gif": "gif", "contact-sheet": "contact_sheet",
                 "merge": "merge", "split": "split", "silence": "silence",
                 "speed": "speed", "watermark": "watermark",
                 "audio-tracks": "audio_tracks"}
    if args.cmd in tool_cmds or args.cmd == "preview":
        if not args.inputs:
            print("錯誤：請提供檔案", file=sys.stderr); return 2
        try:
            s = settings_from_preset(args.preset)
            s.speed_factor = args.factor
            s.split_seconds = args.seconds
            s.watermark_path = args.logo
            s.watermark_pos = args.position
            s.watermark_opacity = args.opacity
            s.watermark_scale = args.scale
            s.gif_fps, s.gif_width = args.gif_fps, args.gif_width
            s.sheet_cols, s.sheet_rows = args.cols, args.rows
            out_dir = args.output or str(Path.home() / "BatchMediaPro-輸出")
            files = [f for f, _ in collect_files(args.inputs, True)] \
                if args.cmd == "merge" else args.inputs
            if args.cmd == "preview":
                result = trial_preview(args.inputs[0], s, out_dir)
                print(result["plain"])
            else:
                result = run_tool(tool_cmds[args.cmd], files, out_dir, s)
                for o in result["outputs"]:
                    print(f"完成：{o}")
                print(result.get("note", ""))
            print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
            return 0
        except (RuntimeError, ValueError) as exc:
            print(f"錯誤：{exc}", file=sys.stderr); return 2
    if args.cmd in ("convert", "watch"):
        if not args.inputs:
            print("錯誤：請提供檔案或資料夾", file=sys.stderr); return 2
        try:
            s = settings_from_preset(args.preset)
        except ValueError as exc:
            print(f"錯誤：{exc}", file=sys.stderr); return 2
        s.parallel = max(1, min(4, args.parallel))
        s.overwrite, s.quality = args.overwrite, args.quality
        s.keep_structure, s.name_template = args.keep_structure, args.name_template
        s.loudnorm, s.deinterlace = args.loudnorm, args.deinterlace
        s.subtitle_mode, s.hwaccel = args.subtitle, args.hwaccel
        s.trim_start, s.trim_end, s.extra_args = (args.trim_start,
                                                  args.trim_end, args.extra_args)
        s.target_mb = args.target_mb
        s.speed_factor = args.speed_factor
        s.watermark_path = args.watermark
        if args.parallel == 1:
            s.parallel = suggested_parallel()
        if args.container:
            s.container = args.container
        if args.vcodec:
            s.vcodec = args.vcodec
        if args.acodec:
            s.acodec = args.acodec
        if args.crf is not None:
            s.crf = args.crf
        out_dir = args.output or str(Path.home() / "BatchMediaPro-輸出")
        try:
            if args.cmd == "watch":
                print(f"監察 {args.inputs[0]} → {out_dir}（Ctrl+C 停止）")
                watch_folder(args.inputs[0], out_dir, s)
                return 0
            files = collect_files(args.inputs, args.recursive)
            if not files:
                print("錯誤：搵唔到影音檔案", file=sys.stderr); return 2
            if args.dry_run:
                pf = preflight(args.inputs, s, out_dir)
                print(pf["report"])
                return 0 if pf["space_ok"] else 1
            if args.skip_duplicates:
                dupes = find_duplicates([f for f, _ in files],
                                        s.duplicate_check)
                drop = {f for d in dupes for f in d["files"][1:]}
                if drop:
                    print(f"跳過 {len(drop)} 個重複檔案")
                    files = [(f, r) for f, r in files if f not in drop]
            jobs = [Job(src=f, rel_dir=rel,
                        settings=Settings.from_dict(s.to_dict()))
                    for f, rel in files]
            def on_update(job: Job):
                print(f"  [{job.status}] {Path(job.src).name} "
                      f"{job.progress:.0f}% {job.speed} {job.error}".rstrip())
            runner = BatchRunner(jobs, out_dir, on_update=on_update,
                                 on_log=print)
            report = runner.run()
            print(json.dumps(report, ensure_ascii=False, indent=1))
            return 0 if report["failed"] == 0 else 1
        except RuntimeError as exc:
            print(f"錯誤：{exc}", file=sys.stderr); return 2
        except KeyboardInterrupt:
            print("\n已停止"); return 130
    return -1  # 無 CLI 指令 -> 開 GUI

# ---------------------------------------------------------------- GUI
def run_gui(initial_files: list[str] | None = None) -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    lang = {"cur": "zh-Hant"}
    def T(key):
        return I18N[lang["cur"]].get(key, key)

    root = tk.Tk()
    root.title(f"{APP_NAME} 批量影音轉檔大師 v{VERSION}")
    root.geometry("1180x980")
    root.minsize(960, 640)
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure("Big.TButton", font=("", 13, "bold"), padding=10)
    style.configure("Card.TButton", font=("", 11), padding=8)
    style.configure("CardOn.TButton", font=("", 11, "bold"), padding=8,
                    background="#0b6e5d", foreground="white")
    style.configure("CardBig.TButton", font=("", 12), padding=10)
    style.configure("CardBigOn.TButton", font=("", 12, "bold"), padding=10,
                    background="#0b6e5d", foreground="white")
    style.configure("Group.TButton", font=("", 11), padding=(10, 6))
    style.configure("GroupOn.TButton", font=("", 11, "bold"), padding=(10, 6),
                    background="#0b6e5d", foreground="white")
    style.configure("Title.TLabel", font=("", 17, "bold"))
    style.configure("Sub.TLabel", font=("", 10), foreground="#555555")

    jobs: list[Job] = []
    settings = settings_from_preset("universal_mp4")
    runner_holder: dict = {"runner": None, "watch_stop": None}
    vars_: dict[str, tk.Variable] = {}

    def V(name, value):
        vars_[name] = tk.StringVar(value=str(value)) if not isinstance(value, bool) \
            else tk.BooleanVar(value=value)
        return vars_[name]

    # ---- 頂欄
    top = ttk.Frame(root, padding=(14, 6))
    top.pack(fill="x")
    ttk.Label(top, text=f"🎬 {APP_NAME} 批量影音轉檔", style="Title.TLabel").pack(side="left")
    lang_var = tk.StringVar(value="繁體中文")
    lang_box = ttk.Combobox(top, textvariable=lang_var, width=11, state="readonly",
                            values=["繁體中文", "简体中文", "English"])
    lang_box.pack(side="right")
    mode_var = tk.StringVar(value="normal")
    ttk.Radiobutton(top, text="進階模式", variable=mode_var, value="advanced",
                    command=lambda: set_mode()).pack(side="right", padx=4)
    ttk.Radiobutton(top, text="普通模式", variable=mode_var, value="normal",
                    command=lambda: set_mode()).pack(side="right", padx=4)
    _ev = ffmpeg_version()
    engine_lbl = ttk.Label(top, text=("FFmpeg ✓" if _ev.startswith("ffmpeg")
                                      else _ev), style="Sub.TLabel")
    engine_lbl.pack(side="right", padx=8)

    status_var = tk.StringVar(value=T("ready") if FFMPEG else ENGINE_HELP)
    # ---- 檔案區
    file_frame = ttk.LabelFrame(root, text="① 檔案清單（可拖放檔案入視窗）", padding=8)
    file_frame.pack(fill="both", expand=True, padx=10, pady=4)
    btn_row = ttk.Frame(file_frame)
    btn_row.pack(fill="x")
    i18n_widgets = {}
    def i18n_btn(parent, key, cmd, **kw):
        b = ttk.Button(parent, text=T(key), command=cmd, **kw)
        i18n_widgets[key] = b
        return b
    i18n_btn(btn_row, "add_files", lambda: add_files_dialog()).pack(side="left", padx=2)
    i18n_btn(btn_row, "add_folder", lambda: add_folder_dialog()).pack(side="left", padx=2)
    recursive_var = tk.BooleanVar(value=True)
    ttk.Checkbutton(btn_row, text="包含子資料夾", variable=recursive_var).pack(side="left", padx=6)
    ttk.Button(btn_row, text="移除選取", command=lambda: remove_selected()).pack(side="left", padx=2)
    i18n_btn(btn_row, "clear", lambda: clear_jobs()).pack(side="left", padx=2)
    ttk.Button(btn_row, text="重試失敗", command=lambda: retry_failed()).pack(side="left", padx=2)
    ttk.Button(btn_row, text="清除完成", command=lambda: clear_done()).pack(side="left", padx=2)
    count_lbl = ttk.Label(btn_row, text="0 個檔案", style="Sub.TLabel")
    count_lbl.pack(side="right")

    cols = ("name", "dur", "info", "size", "status", "prog")
    tree = ttk.Treeview(file_frame, columns=cols, show="headings", height=4,
                        selectmode="extended")
    for col, title, w in (("name", "檔名", 380), ("dur", "時長", 70),
                          ("info", "解析度 / 編碼", 220), ("size", "大小", 90),
                          ("status", "狀態", 90), ("prog", "進度", 150)):
        tree.heading(col, text=title)
        tree.column(col, width=w, anchor="w" if col == "name" else "center")
    tree.pack(fill="both", expand=True, pady=6)

    def refresh_tree():
        tree.delete(*tree.get_children())
        for i, job in enumerate(jobs):
            info = job.info
            tree.insert("", "end", iid=str(i), values=(
                Path(job.src).name,
                fmt_duration(info.duration) if info else "…",
                info.summary() if info else "",
                fmt_size(job.in_size or (info.size if info else 0)),
                job.status,
                f"{job.progress:.0f}% {job.speed} {job.eta}".strip()))
        count_lbl.config(text=f"{len(jobs)} 個檔案")

    def update_row(job):
        try:
            i = jobs.index(job)
        except ValueError:
            return
        def _do():
            if tree.exists(str(i)):
                info = job.info
                tree.item(str(i), values=(
                    Path(job.src).name,
                    fmt_duration(info.duration) if info else "…",
                    info.summary() if info else "",
                    fmt_size(job.in_size or (info.size if info else 0)),
                    job.status + (f"：{job.error[:40]}" if job.error else ""),
                    f"{job.progress:.0f}% {job.speed} {job.eta}".strip()))
            done = sum(j.progress for j in jobs) / max(1, len(jobs))
            overall_var.set(done)
        root.after(0, _do)

    def add_paths(paths, recursive=True):
        added = 0
        existing = {j.src for j in jobs}
        for f, rel in collect_files(paths, recursive):
            if f in existing:
                continue
            job = Job(src=f, rel_dir=rel,
                      settings=Settings.from_dict(settings.to_dict()))
            jobs.append(job)
            added += 1
            def _probe(job=job):
                job.info = probe(job.src)
                job.in_size = job.info.size
                root.after(0, refresh_tree)
            threading.Thread(target=_probe, daemon=True).start()
        refresh_tree()
        status_var.set(f"已加入 {added} 個檔案（共 {len(jobs)} 個）")

    def add_files_dialog():
        files = filedialog.askopenfilenames(
            title="揀影片／音檔",
            filetypes=[("影音檔案", " ".join("*" + e for e in sorted(MEDIA_EXTS))),
                       ("所有檔案", "*.*")])
        if files:
            add_paths(list(files))

    def add_folder_dialog():
        folder = filedialog.askdirectory(title="揀資料夾（批量加入）")
        if folder:
            add_paths([folder], recursive_var.get())

    def remove_selected():
        for iid in sorted(tree.selection(), key=int, reverse=True):
            del jobs[int(iid)]
        refresh_tree()

    def clear_jobs():
        jobs.clear(); refresh_tree()

    def clear_done():
        jobs[:] = [j for j in jobs if j.status != "完成"]
        refresh_tree()

    def retry_failed():
        for j in jobs:
            if j.status in ("失敗", "取消"):
                j.status, j.error, j.progress = "等待", "", 0.0
        refresh_tree()
        status_var.set("失敗檔案已重置，按開始重試")

    # 拖放（有 tkdnd 先啟用，冇就用按鈕，唔假裝）
    try:
        root.tk.call("package", "require", "tkdnd")
        root.tk.call("tkdnd::drop_target", "register", root, "DND_Files")
        root.bind("<<Drop>>", lambda e: add_paths(
            list(root.tk.splitlist(e.data)), recursive_var.get()))
    except Exception:
        pass

    # ---- 預設卡（v1.1.1：分組＋搜尋＋最近使用，首屏只突出常用 6 張大卡）
    preset_frame = ttk.LabelFrame(root, text="② 揀用途（一按即用）", padding=12)
    preset_frame.pack(fill="x", padx=14, pady=6)
    card_buttons: dict[str, ttk.Button] = {}
    group_buttons: dict[str, ttk.Button] = {}
    preset_i18n: list[tuple[str, ttk.Widget]] = []
    preset_group_var = tk.StringVar(value="common")
    preset_search_var = tk.StringVar(value="")
    recent_names: list[str] = recent_presets()

    preset_bar = ttk.Frame(preset_frame)
    preset_bar.pack(fill="x", pady=(0, 8))
    for gkey in PRESET_GROUP_KEYS:
        gb = ttk.Button(preset_bar, text=T(f"group_{gkey}"), style="Group.TButton",
                        command=lambda g=gkey: set_preset_group(g))
        gb.pack(side="left", padx=(0, 6))
        group_buttons[gkey] = gb
        preset_i18n.append((f"group_{gkey}", gb))
    search_lbl = ttk.Label(preset_bar, text=T("search_presets"),
                           font=("", 11, "bold"))
    preset_i18n.append(("search_presets", search_lbl))
    search_entry = ttk.Entry(preset_bar, textvariable=preset_search_var, width=20,
                             font=("", 11))
    search_entry.pack(side="right")
    search_lbl.pack(side="right", padx=(12, 6))
    preset_hint_lbl = ttk.Label(preset_frame, text=T("preset_hint"),
                                style="Sub.TLabel")
    preset_hint_lbl.pack(anchor="w", pady=(0, 6))
    preset_i18n.append(("preset_hint", preset_hint_lbl))
    cards_frame = ttk.Frame(preset_frame)
    cards_frame.pack(fill="x")

    def set_preset_group(gkey):
        preset_group_var.set(gkey)
        if preset_search_var.get():
            preset_search_var.set("")  # trace 會重繪；下面再繪一次保底
        render_cards()

    def render_cards():
        for child in cards_frame.winfo_children():
            child.destroy()
        card_buttons.clear()
        group = preset_group_var.get()
        query = preset_search_var.get()
        for gkey, gb in group_buttons.items():
            gb.configure(style="GroupOn.TButton"
                         if gkey == group and not query.strip()
                         else "Group.TButton")
        names = visible_presets(group, query, recent_names)
        if not names:
            key = "no_recent" if group == "recent" and not query.strip() \
                else "no_preset_found"
            lbl = ttk.Label(cards_frame, text=T(key), font=("", 11),
                            wraplength=1000)
            lbl.grid(row=0, column=0, sticky="w", padx=6, pady=10)
            preset_i18n[:] = [(k, w) for k, w in preset_i18n
                              if w.winfo_exists()]
            preset_i18n.append((key, lbl))
            if key == "no_recent":  # 未有最近紀錄就即刻俾常用，唔使多撳一次
                names = visible_presets("common")
                # 提示佔一行，常用卡由第二行開始
                _grid_cards(names, row_offset=1)
            return
        _grid_cards(names)

    def _grid_cards(names, row_offset=0):
        big = len(names) <= 6
        cols = 3 if big else 5
        for c in range(5):
            cards_frame.columnconfigure(c, weight=1 if c < cols else 0)
        for idx, name in enumerate(names):
            p = PRESETS[name]
            on = name == settings.preset
            style_name = ("CardBigOn.TButton" if on else "CardBig.TButton") \
                if big else ("CardOn.TButton" if on else "Card.TButton")
            b = ttk.Button(cards_frame,
                           text=f"{p['icon']} {p['label']}\n{p['desc']}",
                           style=style_name,
                           command=lambda n=name: choose_preset(n))
            b.grid(row=row_offset + idx // cols, column=idx % cols,
                   padx=6, pady=6, sticky="nsew")
            card_buttons[name] = b

    preset_search_var.trace_add("write", lambda *a: render_cards())
    render_cards()

    def choose_preset(name):
        nonlocal settings
        keep = {k: getattr(settings, k) for k in
                ("parallel", "overwrite", "keep_structure", "name_template",
                 "hwaccel", "loudnorm", "deinterlace", "subtitle_mode",
                 "quality", "resume")}
        settings = settings_from_preset(name, settings)
        for k, v in keep.items():
            setattr(settings, k, v)
        if name in recent_names:
            recent_names.remove(name)
        recent_names.insert(0, name)
        del recent_names[6:]
        # 智能推薦／匯入設定揀咗收起組嘅卡時，自動展開嗰組，唔好令選中卡唔見
        if name not in card_buttons:
            preset_group_var.set(preset_group_of(name))
            if preset_search_var.get():
                preset_search_var.set("")
        render_cards()
        sync_vars_from_settings()
        status_var.set(f"用途：{PRESETS[name]['label']} — {PRESETS[name]['desc']}")

    # ---- 普通設定列
    normal_frame = ttk.Frame(root, padding=(14, 6))
    normal_frame.pack(fill="x")
    ttk.Label(normal_frame, text="畫質：", font=("", 11, "bold")).pack(side="left")
    quality_var = tk.StringVar(value="balanced")
    for q in ("small", "balanced", "high", "lossless"):
        ttk.Radiobutton(normal_frame, text=QUALITY_LABELS[q], variable=quality_var,
                        value=q).pack(side="left", padx=2)
    ttk.Label(normal_frame, text="  輸出資料夾：", font=("", 11, "bold")).pack(side="left")
    out_var = tk.StringVar(value=str(Path.home() / "BatchMediaPro-輸出"))
    ttk.Entry(normal_frame, textvariable=out_var, width=28).pack(side="left", padx=4)
    ttk.Button(normal_frame, text="瀏覽…", command=lambda: out_var.set(
        filedialog.askdirectory() or out_var.get())).pack(side="left")
    keep_struct_var = tk.BooleanVar(value=False)
    ttk.Checkbutton(normal_frame, text="保留資料夾結構",
                    variable=keep_struct_var).pack(side="left", padx=6)
    ttk.Label(normal_frame, text="檔案已存在：").pack(side="left")
    overwrite_var = tk.StringVar(value="改名")
    ttk.Combobox(normal_frame, textvariable=overwrite_var, width=10, state="readonly",
                 values=["跳過", "改名", "覆蓋"]).pack(side="left", padx=4)

    # ---- v1.1.0 工具卡 + 智能助手（普通模式大字大掣白話）
    tools_frame = ttk.LabelFrame(root, text="③ 工具（一按即做，唔使識設定）", padding=10)
    tools_frame.pack(fill="x", padx=14, pady=6)
    # v1.1.3：8 卡分組兩列，每列左邊有分組名，卡更闊更好㩒
    for r, (glabel, tnames) in enumerate(TOOL_GROUPS):
        ttk.Label(tools_frame, text=glabel, font=("", 11, "bold")).grid(
            row=r, column=0, sticky="w", padx=(2, 8), pady=4)
        for c, tname in enumerate(tnames):
            tool = TOOLS[tname]
            b = ttk.Button(tools_frame,
                           text=f"{tool['icon']} {tool['label']}\n{tool['desc']}",
                           style="Card.TButton",
                           command=lambda n=tname: run_tool_gui(n))
            b.grid(row=r, column=c + 1, padx=4, pady=4, sticky="nsew")
            tools_frame.columnconfigure(c + 1, weight=1)
    helper_row = ttk.Frame(tools_frame)
    helper_row.grid(row=len(TOOL_GROUPS), column=0, columnspan=5,
                    sticky="w", pady=(6, 0))
    ttk.Button(helper_row, text="🔍 轉換前預檢（幾大／幾耐／夠唔夠位）",
               style="Card.TButton", command=lambda: preflight_gui()).pack(side="left", padx=2)
    ttk.Button(helper_row, text="💡 智能推薦用途",
               style="Card.TButton", command=lambda: recommend_gui()).pack(side="left", padx=2)
    ttk.Button(helper_row, text="👀 試轉 10 秒預覽",
               style="Card.TButton", command=lambda: preview_gui()).pack(side="left", padx=2)
    ttk.Button(helper_row, text="🕘 歷史紀錄",
               style="Card.TButton", command=lambda: history_gui()).pack(side="left", padx=2)
    ttk.Label(helper_row, text=f"平行任務智能建議：{suggested_parallel()} 個（按 CPU 核心）",
              style="Sub.TLabel").pack(side="left", padx=8)

    # ---- 進階面板（捲動）
    adv_outer = ttk.LabelFrame(root, text="進階設定（唔用唔使理，普通模式已經夠）", padding=6)
    canvas = tk.Canvas(adv_outer, height=170, highlightthickness=0)
    scrollbar = ttk.Scrollbar(adv_outer, orient="vertical", command=canvas.yview)
    adv = ttk.Frame(canvas)
    adv.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.create_window((0, 0), window=adv, anchor="nw")
    canvas.configure(yscrollcommand=scrollbar.set)
    canvas.pack(side="left", fill="both", expand=True)
    scrollbar.pack(side="right", fill="y")

    def field(row, col, label, var, values=None, width=14):
        ttk.Label(adv, text=label).grid(row=row, column=col * 2, sticky="e", padx=4, pady=2)
        if values is not None:
            w = ttk.Combobox(adv, textvariable=var, values=values, width=width)
        else:
            w = ttk.Entry(adv, textvariable=var, width=width)
        w.grid(row=row, column=col * 2 + 1, sticky="w", padx=2, pady=2)
        return w

    def check(row, col, label, var):
        ttk.Checkbutton(adv, text=label, variable=var).grid(
            row=row, column=col * 2, columnspan=2, sticky="w", padx=4, pady=2)

    avail = codec_availability() if FFMPEG else {"video": {}, "audio": {}}
    vcodec_choices = [k for k in VIDEO_CODECS if avail["video"].get(k)]
    acodec_choices = [k for k in AUDIO_CODECS if avail["audio"].get(k)]
    missing_v = [VIDEO_LABELS[k] for k in VIDEO_CODECS if not avail["video"].get(k)]
    missing_a = [AUDIO_LABELS[k] for k in AUDIO_CODECS if not avail["audio"].get(k)]

    V("container", settings.container); V("vcodec", settings.vcodec)
    V("acodec", settings.acodec); V("crf", ""); V("vbitrate", "")
    V("target_mb", "0"); V("speed", "medium"); V("profile", ""); V("level", "")
    V("pix_fmt", ""); V("width", "0"); V("height", "0"); V("fps", "0")
    V("crop", ""); V("rotate", "0"); V("trim_start", ""); V("trim_end", "")
    V("abitrate", "192k"); V("sample_rate", "0"); V("channels", "0")
    V("volume_db", "0"); V("subtitle_mode", "keep"); V("audio_tracks", "all")
    V("subtitle_tracks", "all"); V("hwaccel", "auto"); V("parallel", "1")
    V("name_template", "{name}"); V("extra_args", "")
    V("prores_profile", "3"); V("dnxhr_profile", "dnxhr_hq")
    V("gif_fps", "12"); V("gif_width", "480"); V("sheet_cols", "4")
    V("sheet_rows", "4"); V("split_seconds", "60")
    V("silence_threshold", "-50dB"); V("silence_duration", "0.5")
    V("speed_factor", "1.5"); V("watermark_path", "")
    V("watermark_pos", "bottom-right"); V("watermark_opacity", "0.8")
    V("watermark_scale", "0.2"); V("duplicate_check", "sample")
    V("verify_output", True); V("auto_retry", True)
    for bname in ("autocrop", "hflip", "vflip", "deinterlace", "denoise",
                  "sharpen", "hdr_sdr", "loudnorm", "downmix_stereo",
                  "keep_metadata", "keep_chapters", "resume"):
        V(bname, getattr(settings, bname))

    field(0, 0, "容器", vars_["container"], CONTAINERS)
    field(0, 1, "影片編碼", vars_["vcodec"], vcodec_choices)
    field(0, 2, "音訊編碼", vars_["acodec"], acodec_choices)
    ttk.Button(adv, text="🔍 瀏覽全部編碼", command=lambda: codec_browser()).grid(
        row=0, column=6, padx=4)
    field(1, 0, "CRF（空=預設）", vars_["crf"])
    field(1, 1, "影片位元率", vars_["vbitrate"])
    field(1, 2, "目標大小 MB", vars_["target_mb"])
    ttk.Label(adv, text="（>0 兩遍編碼）", style="Sub.TLabel").grid(row=1, column=6, sticky="w")
    field(2, 0, "編碼速度", vars_["speed"],
          ["ultrafast", "superfast", "veryfast", "faster", "fast", "medium",
           "slow", "slower", "veryslow", "0", "4", "6", "8", "10"])
    field(2, 1, "Profile", vars_["profile"],
          ["", "baseline", "main", "high", "high10", "main10"])
    field(2, 2, "Level", vars_["level"])
    field(3, 0, "像素格式", vars_["pix_fmt"],
          ["", "yuv420p", "yuv420p10le", "yuv422p", "yuv422p10le", "yuv444p"])
    field(3, 1, "寬（0=原）", vars_["width"])
    field(3, 2, "高（0=原）", vars_["height"])
    field(4, 0, "幀率 fps", vars_["fps"])
    field(4, 1, "裁邊 w:h:x:y", vars_["crop"])
    field(4, 2, "旋轉", vars_["rotate"], ["0", "90", "180", "270"])
    check(5, 0, "自動去黑邊", vars_["autocrop"])
    check(5, 1, "交錯還原流暢（25i→50p）", vars_["deinterlace"])
    check(5, 2, "HDR 轉 SDR", vars_["hdr_sdr"])
    check(6, 0, "降噪", vars_["denoise"])
    check(6, 1, "銳化", vars_["sharpen"])
    check(6, 2, "水平翻轉", vars_["hflip"])
    check(7, 0, "垂直翻轉", vars_["vflip"])
    field(7, 1, "修剪開始", vars_["trim_start"])
    field(7, 2, "修剪結束", vars_["trim_end"])
    field(8, 0, "音訊位元率", vars_["abitrate"],
          ["64k", "96k", "128k", "160k", "192k", "256k", "320k"])
    field(8, 1, "採樣率 Hz", vars_["sample_rate"],
          ["0", "22050", "44100", "48000", "96000"])
    field(8, 2, "聲道（0=原）", vars_["channels"], ["0", "1", "2", "6"])
    check(9, 0, "響度正規化 loudnorm", vars_["loudnorm"])
    check(9, 1, "混音至立體聲", vars_["downmix_stereo"])
    field(9, 2, "音量 dB", vars_["volume_db"])
    field(10, 0, "字幕", vars_["subtitle_mode"], ["keep", "burn", "extract", "none"])
    field(10, 1, "音軌選擇", vars_["audio_tracks"], ["all", "first", "0", "0,1"])
    field(10, 2, "字幕軌選擇", vars_["subtitle_tracks"], ["all", "first", "0"])
    field(11, 0, "硬件加速", vars_["hwaccel"],
          ["auto", "off", "nvenc", "qsv", "videotoolbox", "amf", "vaapi"])
    field(11, 1, "平行工作數", vars_["parallel"], ["1", "2", "3", "4"])
    field(11, 2, "檔名範本", vars_["name_template"])
    ttk.Label(adv, text="{name} {preset} {date} {index}",
              style="Sub.TLabel").grid(row=11, column=6, sticky="w")
    check(12, 0, "保留 metadata", vars_["keep_metadata"])
    check(12, 1, "保留章節", vars_["keep_chapters"])
    check(12, 2, "中斷續跑（狀態檔）", vars_["resume"])
    field(13, 0, "ProRes 等級", vars_["prores_profile"], ["0", "1", "2", "3", "4"])
    field(13, 1, "DNxHR 等級", vars_["dnxhr_profile"],
          ["dnxhr_lb", "dnxhr_sq", "dnxhr_hq", "dnxhr_hqx", "dnxhr_444"])
    field(13, 2, "自訂額外參數", vars_["extra_args"], width=22)
    if missing_v or missing_a:
        ttk.Label(adv, text="本機 FFmpeg 未包含（唔會假裝可用）："
                  + "、".join(missing_v + missing_a),
                  foreground="#b06000").grid(row=14, column=0, columnspan=7,
                                             sticky="w", padx=4)
    field(15, 0, "GIF fps", vars_["gif_fps"])
    field(15, 1, "GIF 寬", vars_["gif_width"])
    field(15, 2, "聯絡表欄×行", vars_["sheet_cols"])
    field(16, 0, "聯絡表行數", vars_["sheet_rows"])
    field(16, 1, "分割每段秒", vars_["split_seconds"])
    field(16, 2, "變速倍數", vars_["speed_factor"],
          ["0.5", "0.75", "1.25", "1.5", "2"])
    field(17, 0, "靜音門檻", vars_["silence_threshold"])
    field(17, 1, "靜音最短秒", vars_["silence_duration"])
    field(17, 2, "重複偵測", vars_["duplicate_check"], ["off", "sample", "full"])
    field(18, 0, "水印圖路徑", vars_["watermark_path"], width=22)
    ttk.Button(adv, text="揀圖…", command=lambda: vars_["watermark_path"].set(
        filedialog.askopenfilename(filetypes=[("圖片", "*.png *.jpg *.jpeg *.webp")])
        or vars_["watermark_path"].get())).grid(row=18, column=2, padx=2)
    field(18, 1, "水印位置", vars_["watermark_pos"],
          ["bottom-right", "bottom-left", "top-right", "top-left", "center"])
    field(19, 0, "水印透明度", vars_["watermark_opacity"])
    field(19, 1, "水印大小比例", vars_["watermark_scale"])
    check(19, 2, "輸出完整性驗證", vars_["verify_output"])
    check(20, 0, "失敗自動重試（安全參數）", vars_["auto_retry"])
    adv_btns = ttk.Frame(adv)
    adv_btns.grid(row=21, column=0, columnspan=7, sticky="w", pady=4)
    ttk.Button(adv_btns, text="👁 指令預覽", command=lambda: preview_cmd()).pack(side="left", padx=2)
    ttk.Button(adv_btns, text="💾 匯出設定 JSON", command=lambda: save_preset()).pack(side="left", padx=2)
    ttk.Button(adv_btns, text="📂 匯入設定 JSON", command=lambda: load_preset()).pack(side="left", padx=2)
    watch_var = tk.BooleanVar(value=False)
    ttk.Checkbutton(adv_btns, text="監察輸出旁 watch 資料夾自動轉檔",
                    variable=watch_var, command=lambda: toggle_watch()).pack(side="left", padx=6)

    def sync_vars_from_settings():
        for name, var in vars_.items():
            val = getattr(settings, name, "")
            var.set("" if val is None else val)

    def collect_settings() -> Settings:
        s = Settings.from_dict(settings.to_dict())
        s.quality = quality_var.get()
        s.keep_structure = keep_struct_var.get()
        s.overwrite = {"跳過": "skip", "改名": "rename", "覆蓋": "overwrite"}.get(overwrite_var.get(), "rename")
        if mode_var.get() == "advanced":
            for name, var in vars_.items():
                raw = var.get()
                cur = getattr(s, name)
                try:
                    if isinstance(cur, bool):
                        setattr(s, name, bool(raw))
                    elif isinstance(cur, int):
                        setattr(s, name, int(float(raw)) if str(raw).strip() else 0)
                    elif isinstance(cur, float):
                        setattr(s, name, float(raw) if str(raw).strip() else 0.0)
                    elif name == "crf":
                        s.crf = int(raw) if str(raw).strip() else s.crf
                    else:
                        setattr(s, name, str(raw))
                except (ValueError, TypeError):
                    raise ValueError(f"進階設定「{name}」數值唔啱：{raw}")
            s.parallel = max(1, min(4, s.parallel))
        return s

    def set_mode():
        if mode_var.get() == "advanced":
            tree.configure(height=3)
            root.geometry("1180x1080")
            adv_outer.pack(fill="x", padx=10, pady=4, before=bottom_frame)
        else:
            tree.configure(height=4)
            root.geometry("1180x980")
            adv_outer.pack_forget()

    def codec_browser():
        if not FFMPEG:
            messagebox.showerror("缺引擎", ENGINE_HELP); return
        enc = list_encoders()
        win = tk.Toplevel(root)
        win.title(f"全部可用編碼（本機 FFmpeg 共 {len(enc)} 個）")
        win.geometry("640x520")
        ttk.Label(win, text="搜尋後雙擊選用（會填入自訂編碼）。只列本機真有嘅編碼。",
                  style="Sub.TLabel").pack(anchor="w", padx=10, pady=6)
        search = tk.StringVar()
        ttk.Entry(win, textvariable=search).pack(fill="x", padx=10)
        lb = tk.Listbox(win, font=("", 10))
        lb.pack(fill="both", expand=True, padx=10, pady=8)
        items = sorted(enc.items(), key=lambda kv: (kv[1]["type"], kv[0]))
        def refill(*_):
            q = search.get().lower()
            lb.delete(0, "end")
            for name, e in items:
                label = f"[{e['type']}] {name} — {e['desc']}"
                if q in label.lower():
                    lb.insert("end", label)
        search.trace_add("write", refill)
        refill()
        def pick(_event):
            sel = lb.curselection()
            if not sel:
                return
            text = lb.get(sel[0])
            kind, name = text[1], text.split("] ")[1].split(" —")[0]
            if kind == "V":
                vars_["vcodec"].set(f"custom:{name}")
            elif kind == "A":
                vars_["acodec"].set(f"custom:{name}")
            status_var.set(f"已選自訂編碼：{name}（進階模式生效）")
            win.destroy()
        lb.bind("<Double-Button-1>", pick)

    def preview_cmd():
        try:
            s = collect_settings()
            src = jobs[0].src if jobs else "範例影片.mp4"
            info = (jobs[0].info if jobs and jobs[0].info
                    else MediaInfo(path=src, duration=60, width=1920, height=1080,
                                   vcodec="h264", acodec="aac",
                                   video_streams=[{}], audio_streams=[{}]))
            dst = str(Path(out_var.get()) / f"輸出.{s.container}")
            cmd, notes = build_command(s, src, dst, info)
            text = " ".join(shlex.quote(c) for c in cmd)
            if notes:
                text += "\n\n備註：" + "；".join(notes)
        except Exception as exc:
            text = f"無法產生指令：{exc}"
        win = tk.Toplevel(root)
        win.title("FFmpeg 指令預覽（可複製）")
        win.geometry("760x260")
        txt = tk.Text(win, wrap="word", font=("Consolas", 10))
        txt.insert("1.0", text)
        txt.pack(fill="both", expand=True, padx=10, pady=10)
        ttk.Button(win, text="複製指令", command=lambda: (
            root.clipboard_clear(), root.clipboard_append(text))).pack(pady=6)

    def save_preset():
        path = filedialog.asksaveasfilename(defaultextension=".json",
                                            filetypes=[("JSON 預設", "*.json")])
        if path:
            Path(path).write_text(json.dumps(collect_settings().to_dict(),
                                             ensure_ascii=False, indent=1),
                                  encoding="utf-8")
            status_var.set(f"預設已儲存：{path}")

    def load_preset():
        nonlocal settings
        path = filedialog.askopenfilename(filetypes=[("JSON 預設", "*.json")])
        if path:
            settings = Settings.from_dict(
                json.loads(Path(path).read_text(encoding="utf-8")))
            quality_var.set(settings.quality)
            keep_struct_var.set(settings.keep_structure)
            overwrite_var.set({"skip": "跳過", "rename": "改名", "overwrite": "覆蓋"}.get(settings.overwrite, "改名"))
            sync_vars_from_settings()
            if settings.preset in PRESETS and settings.preset not in card_buttons:
                preset_group_var.set(preset_group_of(settings.preset))
                preset_search_var.set("")
            render_cards()
            status_var.set(f"預設已載入：{path}")

    def toggle_watch():
        if watch_var.get():
            try:
                s = collect_settings()
            except ValueError as exc:
                messagebox.showerror("設定錯誤", str(exc)); watch_var.set(False); return
            watch_dir = Path(out_var.get()).parent / "BatchMediaPro-watch"
            watch_dir.mkdir(parents=True, exist_ok=True)
            stop = threading.Event()
            runner_holder["watch_stop"] = stop
            threading.Thread(target=watch_folder,
                             args=(str(watch_dir), out_var.get(), s),
                             kwargs={"stop": stop,
                                     "on_log": lambda m: root.after(
                                         0, status_var.set, m)},
                             daemon=True).start()
            status_var.set(f"監察中：將檔案放入 {watch_dir} 會自動轉檔")
        else:
            stop = runner_holder.get("watch_stop")
            if stop:
                stop.set()
            status_var.set("已停止監察")

    # ---- 底欄
    bottom_frame = ttk.Frame(root, padding=10)
    bottom_frame.pack(fill="x", side="bottom")
    overall_var = tk.DoubleVar(value=0)
    ttk.Progressbar(bottom_frame, variable=overall_var, maximum=100).pack(
        fill="x", pady=(0, 6))
    btns = ttk.Frame(bottom_frame)
    btns.pack(fill="x")
    start_btn = ttk.Button(btns, text=T("start"), style="Big.TButton",
                           command=lambda: start_batch())
    start_btn.pack(side="left", padx=3)
    pause_btn = ttk.Button(btns, text=T("pause"), style="Big.TButton",
                           command=lambda: toggle_pause(), state="disabled")
    pause_btn.pack(side="left", padx=3)
    cancel_btn = ttk.Button(btns, text=T("cancel"), style="Big.TButton",
                            command=lambda: cancel_batch(), state="disabled")
    cancel_btn.pack(side="left", padx=3)
    ttk.Button(btns, text="開啟輸出資料夾", command=lambda: open_out()).pack(
        side="left", padx=3)
    ttk.Label(bottom_frame, textvariable=status_var, style="Sub.TLabel",
              wraplength=1100).pack(anchor="w", pady=(6, 0))
    log_text = tk.Text(bottom_frame, height=3, font=("", 9), state="disabled")
    log_text.pack(fill="x", pady=(4, 0))

    def log(msg):
        def _do():
            log_text.configure(state="normal")
            log_text.insert("end", msg + "\n")
            log_text.see("end")
            log_text.configure(state="disabled")
            status_var.set(msg)
        root.after(0, _do)

    def open_out():
        folder = Path(out_var.get())
        folder.mkdir(parents=True, exist_ok=True)
        if platform.system() == "Windows":
            os.startfile(folder)  # noqa: S606
        elif platform.system() == "Darwin":
            subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)])

    def _selected_or_all():
        sel = [jobs[int(i)] for i in tree.selection()]
        return sel or list(jobs)

    def _show_text(title, text):
        win = tk.Toplevel(root)
        win.title(title); win.geometry("720x420")
        txt = tk.Text(win, wrap="word", font=("", 11))
        txt.insert("1.0", text); txt.pack(fill="both", expand=True, padx=10, pady=10)

    def preflight_gui():
        if not jobs:
            messagebox.showinfo("未有檔案", "請先加入檔案。"); return
        try:
            s = collect_settings()
        except ValueError as exc:
            messagebox.showerror("設定錯誤", str(exc)); return
        status_var.set("預檢中…")
        def _run():
            pf = preflight([j.src for j in jobs], s, out_var.get())
            text = pf["plain"] if mode_var.get() == "normal" else pf["report"]
            root.after(0, lambda: (_show_text("轉換前預檢", text),
                                   status_var.set(pf["plain"])))
        threading.Thread(target=_run, daemon=True).start()

    def recommend_gui():
        if not jobs:
            messagebox.showinfo("未有檔案", "請先加入檔案。"); return
        job = _selected_or_all()[0]
        info = job.info or probe(job.src)
        preset, reason = recommend_preset(info)
        choose_preset(preset)
        if info.interlaced:
            vars_["deinterlace"].set(True)
        status_var.set(f"💡 推薦「{PRESETS[preset]['label']}」：{reason}")
        log(f"智能推薦 {Path(job.src).name} → {PRESETS[preset]['label']}：{reason}")

    def preview_gui():
        if not jobs:
            messagebox.showinfo("未有檔案", "請先加入檔案。"); return
        try:
            s = collect_settings()
        except ValueError as exc:
            messagebox.showerror("設定錯誤", str(exc)); return
        job = _selected_or_all()[0]
        status_var.set("試轉 10 秒中…（唔影響正式佇列）")
        def _run():
            try:
                result = trial_preview(job.src, s, out_var.get())
                log(f"試轉預覽：{result['plain']}；試片：{result['preview']}")
            except Exception as exc:
                log(f"試轉失敗：{exc}")
        threading.Thread(target=_run, daemon=True).start()

    def run_tool_gui(tool):
        if not jobs:
            messagebox.showinfo("未有檔案", "請先加入檔案。"); return
        try:
            s = collect_settings()
        except ValueError as exc:
            messagebox.showerror("設定錯誤", str(exc)); return
        if tool == "watermark" and not s.watermark_path:
            path = filedialog.askopenfilename(
                title="揀水印／Logo 圖",
                filetypes=[("圖片", "*.png *.jpg *.jpeg *.webp")])
            if not path:
                return
            s.watermark_path = path
            vars_["watermark_path"].set(path)
        if tool == "speed" and mode_var.get() == "normal":
            s.speed_factor = 1.5
        chosen = jobs if tool == "merge" else _selected_or_all()
        inputs = [j.src for j in chosen]
        status_var.set(f"工具執行中：{TOOLS[tool]['label']}…")
        def _run():
            try:
                result = run_tool(tool, inputs, out_var.get(), s)
                log(f"{TOOLS[tool]['label']}完成：{len(result['outputs'])} 個輸出"
                    f"（{result.get('note','')}）→ {out_var.get()}")
            except Exception as exc:
                log(f"{TOOLS[tool]['label']}失敗：{exc}")
        threading.Thread(target=_run, daemon=True).start()

    def history_gui():
        entries = load_history(50)
        win = tk.Toplevel(root)
        win.title("歷史紀錄（最近批量任務）"); win.geometry("820x460")
        lb = tk.Listbox(win, font=("", 10))
        lb.pack(fill="both", expand=True, padx=10, pady=10)
        for e in entries:
            lb.insert("end", f"{e.get('time','')} [{e.get('tool','convert')}] "
                             f"成功 {e.get('done',0)}／失敗 {e.get('failed',0)} "
                             f"→ {e.get('output_dir','')}")
        if not entries:
            lb.insert("end", "（未有紀錄）")
        row = ttk.Frame(win); row.pack(pady=6)
        def _entry():
            sel = lb.curselection()
            return entries[sel[0]] if sel and entries else None
        def _rerun():
            e = _entry()
            if not e:
                return
            jobs.clear()
            add_paths([f for f in e.get("inputs", []) if Path(f).exists()])
            out_var.set(e.get("output_dir", out_var.get()))
            win.destroy()
            status_var.set("已載入歷史任務，按開始重跑")
        def _open():
            e = _entry()
            if e and e.get("output_dir"):
                out_var.set(e["output_dir"]); open_out()
        ttk.Button(row, text="一鍵重跑", command=_rerun).pack(side="left", padx=4)
        ttk.Button(row, text="開輸出資料夾", command=_open).pack(side="left", padx=4)

    def start_batch():
        if not FFMPEG:
            messagebox.showerror("缺引擎", ENGINE_HELP); return
        todo = [j for j in jobs if j.status in ("等待", "失敗", "取消")]
        if not todo:
            messagebox.showinfo("未有檔案", "請先加入檔案（或全部已完成）。")
            return
        try:
            s = collect_settings()
        except ValueError as exc:
            messagebox.showerror("設定錯誤", str(exc)); return
        for j in todo:
            j.settings = Settings.from_dict(s.to_dict())
            j.status, j.error, j.progress = "等待", "", 0.0
        refresh_tree()
        runner = BatchRunner(todo, out_var.get(), on_update=update_row, on_log=log)
        runner_holder["runner"] = runner
        start_btn.configure(state="disabled")
        pause_btn.configure(state="normal", text=T("pause"))
        cancel_btn.configure(state="normal")
        def _run():
            try:
                report = runner.run()
                log(f"報告：成功 {report['done']}／失敗 {report['failed']}／"
                    f"跳過 {report['skipped']}；原大小 {fmt_size(report['in_bytes'])}"
                    f" → {fmt_size(report['out_bytes'])}"
                    f"（節省 {fmt_size(max(0, report['saved_bytes']))}）")
            except Exception as exc:
                log(f"錯誤：{exc}")
            finally:
                root.after(0, lambda: (start_btn.configure(state="normal"),
                                       pause_btn.configure(state="disabled"),
                                       cancel_btn.configure(state="disabled"),
                                       refresh_tree()))
        threading.Thread(target=_run, daemon=True).start()

    def toggle_pause():
        runner = runner_holder.get("runner")
        if not runner:
            return
        if runner.paused.is_set():
            runner.resume(); pause_btn.configure(text=T("pause"))
        else:
            runner.pause(); pause_btn.configure(text=T("resume"))

    def cancel_batch():
        runner = runner_holder.get("runner")
        if runner:
            runner.cancel()

    def on_lang(_event=None):
        lang["cur"] = {"繁體中文": "zh-Hant", "简体中文": "zh-Hans",
                       "English": "en"}[lang_var.get()]
        for key, widget in i18n_widgets.items():
            widget.configure(text=T(key))
        for key, widget in preset_i18n:
            if widget.winfo_exists():
                widget.configure(text=T(key))
        start_btn.configure(text=T("start"))
        cancel_btn.configure(text=T("cancel"))
        pause_btn.configure(text=T("pause"))
    lang_box.bind("<<ComboboxSelected>>", on_lang)

    choose_preset("universal_mp4")
    if initial_files:
        add_paths(initial_files)
    if not FFMPEG:
        messagebox.showwarning("缺 FFmpeg 引擎", ENGINE_HELP)
    root.mainloop()
    return 0

def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # 直接拖檔案到程式圖示：全部係現存路徑就開 GUI 並加入
    if argv and all(Path(a).exists() for a in argv):
        return run_gui(argv)
    result = cli(argv)
    if result == -1:
        return run_gui()
    return result

if __name__ == "__main__":
    raise SystemExit(main())
