#!/usr/bin/env python3
"""打包前下載 FFmpeg/ffprobe 入 packaging/bundled-tools/，
PyInstaller spec 會將佢哋打包入 App，用戶零安裝、零設定。

來源（官方/社群建置，HTTPS）：
  Windows/Linux: BtbN FFmpeg-Builds GPL 建置（連授權檔）
  macOS: Martin Riedl 靜態建置（主來源，按 arm64/x86_64 分開），
         OSXExperts 靜態建置（後備）；主來源失敗自動試後備。
只抽 ffmpeg/ffprobe + LICENSE，防路徑穿越；下載後驗證可執行。
"""
from __future__ import annotations
import io, platform, subprocess, sys, tarfile, time, urllib.request, zipfile
from pathlib import Path

# Windows CI 主控台預設 cp1252，印中文會 UnicodeEncodeError；
# 強制 stdout/stderr 用 UTF-8（唔得就以 ? 代替，唔好令打包失敗）。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

OUT = Path(__file__).resolve().parent / "bundled-tools"
WANTED = {"ffmpeg", "ffprobe", "ffmpeg.exe", "ffprobe.exe"}


def _mac_sources(machine: str) -> list[list[tuple[str, str]]]:
    if machine in ("arm64", "aarch64"):
        primary = [
            ("https://ffmpeg.martin-riedl.de/download/macos/arm64/"
             "1789931890_9.0.2/ffmpeg.zip", "zip"),
            ("https://ffmpeg.martin-riedl.de/download/macos/arm64/"
             "1789931890_9.0.2/ffprobe.zip", "zip"),
        ]
        fallback = [
            ("https://www.osxexperts.net/ffmpeg80arm.zip", "zip"),
            ("https://www.osxexperts.net/ffprobe80arm.zip", "zip"),
        ]
    else:  # x86_64 / Intel
        primary = [
            ("https://ffmpeg.martin-riedl.de/download/macos/amd64/"
             "1789931006_9.0.2/ffmpeg.zip", "zip"),
            ("https://ffmpeg.martin-riedl.de/download/macos/amd64/"
             "1789931006_9.0.2/ffprobe.zip", "zip"),
        ]
        fallback = [
            ("https://www.osxexperts.net/ffmpeg80intel.zip", "zip"),
            ("https://www.osxexperts.net/ffprobe80intel.zip", "zip"),
        ]
    return [primary, fallback]


def download_sources(system: str | None = None,
                     machine: str | None = None) -> list[list[tuple[str, str]]]:
    """回傳來源組清單：每組係一齊下載嘅 (url, kind)，
    第一組失敗先試下一組。"""
    system = system or platform.system()
    machine = (machine or platform.machine()).lower()
    if system == "Windows":
        return [[("https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/"
                  "ffmpeg-master-latest-win64-gpl.zip", "zip")]]
    if system == "Darwin":
        return _mac_sources(machine)
    arch = "linuxarm64" if machine in ("aarch64", "arm64") else "linux64"
    return [[(f"https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/"
              f"ffmpeg-master-latest-{arch}-gpl.tar.xz", "tar.xz")]]


def downloads() -> list[tuple[str, str]]:
    """主來源清單（保留舊介面）。"""
    return download_sources()[0]


def extract(data: bytes, kind: str) -> None:
    if kind == "zip":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                name = Path(info.filename).name
                if info.is_dir():
                    continue
                if name in WANTED:
                    (OUT / name).write_bytes(z.read(info))
                elif name.upper().startswith("LICENSE"):
                    (OUT / "FFMPEG-LICENSE.txt").write_bytes(z.read(info))
    else:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:xz") as t:
            for member in t.getmembers():
                name = Path(member.name).name
                if not member.isfile():
                    continue
                f = t.extractfile(member)
                if not f:
                    continue
                if name in WANTED:
                    (OUT / name).write_bytes(f.read())
                elif name.upper().startswith("LICENSE"):
                    (OUT / "FFMPEG-LICENSE.txt").write_bytes(f.read())


def fetch(url: str, kind: str, attempts: int = 3) -> None:
    """下載單一檔案並抽取；失敗重試，全部失敗先拋出最後錯誤。"""
    last_exc: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            print(f"下載 {url}（第 {attempt}/{attempts} 次）")
            req = urllib.request.Request(
                url, headers={"User-Agent": "BatchMediaPro-packaging"})
            with urllib.request.urlopen(req, timeout=300) as resp:
                extract(resp.read(), kind)
            return
        except Exception as exc:  # 網絡/HTTP/解壓錯誤都重試
            last_exc = exc
            print(f"下載失敗：{url} -> {exc}", file=sys.stderr)
            if attempt < attempts:
                time.sleep(2 * attempt)
    assert last_exc is not None
    raise last_exc


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    exe = ".exe" if platform.system() == "Windows" else ""
    errors: list[str] = []
    for idx, group in enumerate(download_sources(), start=1):
        try:
            for url, kind in group:
                fetch(url, kind)
            missing = [n for n in (f"ffmpeg{exe}", f"ffprobe{exe}")
                       if not (OUT / n).exists()]
            if missing:
                raise RuntimeError(f"下載後搵唔到 {', '.join(missing)}")
            break
        except Exception as exc:
            errors.append(f"來源組 {idx}（{group[0][0]} …）：{exc}")
            print(f"來源組 {idx} 失敗，試下一個來源…", file=sys.stderr)
    else:
        print("錯誤：全部下載來源都失敗：", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    for name in (f"ffmpeg{exe}", f"ffprobe{exe}"):
        (OUT / name).chmod(0o755)
    r = subprocess.run([str(OUT / f"ffmpeg{exe}"), "-version"],
                       capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=30)
    if r.returncode != 0:
        print("錯誤：下載嘅 ffmpeg 無法執行", file=sys.stderr)
        return 1
    print(r.stdout.splitlines()[0] if r.stdout.splitlines() else "ffmpeg OK")
    print(f"引擎已放入 {OUT}（{sum(f.stat().st_size for f in OUT.iterdir())//1048576} MB）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
