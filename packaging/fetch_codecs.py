#!/usr/bin/env python3
"""打包前下載 FFmpeg/ffprobe 入 packaging/bundled-tools/，
PyInstaller spec 會將佢哋打包入 App，用戶零安裝、零設定。

來源（官方/社群建置，HTTPS）：
  Windows/Linux: BtbN FFmpeg-Builds GPL 建置（連授權檔）
  macOS: evermeet.cx 靜態建置
只抽 ffmpeg/ffprobe + LICENSE，防路徑穿越；下載後驗證可執行。
"""
from __future__ import annotations
import io, platform, shutil, subprocess, sys, tarfile, urllib.request, zipfile
from pathlib import Path

OUT = Path(__file__).resolve().parent / "bundled-tools"
WANTED = {"ffmpeg", "ffprobe", "ffmpeg.exe", "ffprobe.exe"}

def downloads() -> list[tuple[str, str]]:
    system, machine = platform.system(), platform.machine().lower()
    if system == "Windows":
        return [("https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/"
                 "ffmpeg-master-latest-win64-gpl.zip", "zip")]
    if system == "Darwin":
        return [("https://evermeet.cx/ffmpeg/getrelease/zip", "zip"),
                ("https://evermeet.cx/ffprobe/getrelease/zip", "zip")]
    arch = "linuxarm64" if machine in ("aarch64", "arm64") else "linux64"
    return [(f"https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/"
             f"ffmpeg-master-latest-{arch}-gpl.tar.xz", "tar.xz")]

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

def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for url, kind in downloads():
        print(f"下載 {url}")
        req = urllib.request.Request(url, headers={"User-Agent": "BatchMediaPro-packaging"})
        with urllib.request.urlopen(req, timeout=300) as resp:
            extract(resp.read(), kind)
    exe = ".exe" if platform.system() == "Windows" else ""
    for name in (f"ffmpeg{exe}", f"ffprobe{exe}"):
        f = OUT / name
        if not f.exists():
            print(f"錯誤：下載後搵唔到 {name}", file=sys.stderr)
            return 1
        f.chmod(0o755)
    r = subprocess.run([str(OUT / f"ffmpeg{exe}"), "-version"],
                       capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        print("錯誤：下載嘅 ffmpeg 無法執行", file=sys.stderr)
        return 1
    print(r.stdout.splitlines()[0])
    print(f"引擎已放入 {OUT}（{sum(f.stat().st_size for f in OUT.iterdir())//1048576} MB）")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
