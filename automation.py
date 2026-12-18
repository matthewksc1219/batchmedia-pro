#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BatchMedia Pro 一鍵自動化流水線：測試 → 打包 zip → SHA-256 校驗 →
上載清單（UTF-8 文字檔／二進制檔／workflow 檔）→ 合併報告。
用法：python3 automation.py [--skip-tests] [--out-dir dist]
唔會上載 GitHub、唔會發布 Release；只產生本機產物同清單。
"""
from __future__ import annotations
import argparse, hashlib, json, subprocess, sys, zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXCLUDE_DIRS = {".git", "__pycache__", "dist", ".pytest_cache"}
EXCLUDE_FILES = {"automation_report.md", "upload_manifest.json"}


def collect() -> list[Path]:
    out = []
    for p in sorted(ROOT.rglob("*")):
        rel = p.relative_to(ROOT)
        if any(part in EXCLUDE_DIRS for part in rel.parts):
            continue
        if p.is_file() and p.name not in EXCLUDE_FILES \
                and not p.name.endswith((".pyc", ".part")):
            out.append(p)
    return out


def classify(p: Path) -> str:
    rel = p.relative_to(ROOT).as_posix()
    if rel.startswith(".github/workflows/"):
        return "workflow"
    try:
        p.read_text(encoding="utf-8")
        return "utf8"
    except (UnicodeDecodeError, ValueError):
        return "binary"


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="BatchMedia Pro 一鍵自動化流水線")
    ap.add_argument("--skip-tests", action="store_true", help="跳過測試（只打包）")
    ap.add_argument("--out-dir", default=str(ROOT / "dist"))
    ap.add_argument("--zip-name", default="BatchMediaPro.zip")
    args = ap.parse_args(argv)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    steps = []

    # 1. 測試
    if args.skip_tests:
        steps.append(("測試", "跳過（--skip-tests）"))
    else:
        r = subprocess.run([sys.executable, "-m", "unittest", "discover",
                            "-s", "tests"], cwd=ROOT,
                           capture_output=True, text=True, timeout=3600)
        tail = (r.stderr or r.stdout).strip().splitlines()[-3:]
        steps.append(("測試", "通過：" + " / ".join(tail)
                      if r.returncode == 0 else "失敗：" + " / ".join(tail)))
        if r.returncode != 0:
            print("\n".join(f"- {a}：{b}" for a, b in steps))
            return 1

    # 2. 打包 zip
    files = collect()
    zip_path = out_dir / args.zip_name
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.relative_to(ROOT).as_posix())
    steps.append(("打包", f"{zip_path}（{len(files)} 個檔案，"
                          f"{zip_path.stat().st_size} bytes）"))

    # 3. SHA-256 校驗
    digest = sha256_file(zip_path)
    (out_dir / (args.zip_name + ".sha256")).write_text(
        f"{digest}  {args.zip_name}\n", encoding="utf-8")
    steps.append(("SHA-256", digest))

    # 4. 上載清單
    manifest = {"generated": datetime.now().isoformat(timespec="seconds"),
                "zip": str(zip_path), "zip_sha256": digest,
                "utf8": [], "binary": [], "workflow": []}
    for p in files:
        manifest[classify(p)].append({
            "path": p.relative_to(ROOT).as_posix(),
            "bytes": p.stat().st_size, "sha256": sha256_file(p)})
    manifest_path = out_dir / "upload_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                             encoding="utf-8")
    steps.append(("上載清單",
                  f"UTF-8 {len(manifest['utf8'])}、二進制 {len(manifest['binary'])}、"
                  f"workflow {len(manifest['workflow'])} → {manifest_path}"))

    # 5. 合併報告
    report = ["# BatchMedia Pro 自動化合併報告", "",
              f"時間：{manifest['generated']}", ""]
    report += [f"- **{a}**：{b}" for a, b in steps]
    report += ["", "## 上載清單分類", "",
               f"- UTF-8 文字檔（連接器 snapshot 可上載）：{len(manifest['utf8'])}",
               f"- 二進制檔（需其他方式上載）：{len(manifest['binary'])}"
               + ("：" + "、".join(x["path"] for x in manifest["binary"])
                  if manifest["binary"] else ""),
               f"- workflow 檔（連接器無權限，需手動放一次）：{len(manifest['workflow'])}"
               + ("：" + "、".join(x["path"] for x in manifest["workflow"])
                  if manifest["workflow"] else ""),
               "", "本流水線唔會上載 GitHub、唔會發布 Release。"]
    report_path = out_dir / "automation_report.md"
    report_path.write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report))
    print(f"\n合併報告：{report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
