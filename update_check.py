#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""溫和新版本提示（統一標準）：只 GET GitHub raw version.json，唔傳用戶資料、
唔帶識別碼、唔追蹤；離線/失敗靜默；唔強制更新。
檢查頻率（每日預設/每週/關閉）、稍後 7 日、跳過此版存用戶 config 目錄。"""
from __future__ import annotations
import json, os, platform, queue, re, threading, time, urllib.request, webbrowser
from pathlib import Path

APP_ID = "batchmedia-pro"
REPO = "batchmedia-pro"
VERSION_URL = "https://raw.githubusercontent.com/matthewksc1219/batchmedia-pro/main/version.json"
REPO_URL = "https://github.com/matthewksc1219/batchmedia-pro"
TIMEOUT = 3
SNOOZE_DAYS = 7
FREQUENCIES = ("daily", "weekly", "off")

STRINGS = {
 "zh-Hant": {"new": "有新版本 v{v} 可用（目前 v{c}）。{notes}", "update": "立即更新",
   "snooze": "稍後提醒", "skip": "跳過此版", "close": "關閉",
   "daily": "每日檢查", "weekly": "每週檢查", "off": "關閉檢查",
   "uptodate": "已是最新版本 v{c}。", "failed": "暫時未能檢查新版本（離線或網絡問題），唔影響使用。"},
 "zh-Hans": {"new": "有新版本 v{v} 可用（目前 v{c}）。{notes}", "update": "立即更新",
   "snooze": "稍后提醒", "skip": "跳过此版", "close": "关闭",
   "daily": "每日检查", "weekly": "每周检查", "off": "关闭检查",
   "uptodate": "已是最新版本 v{c}。", "failed": "暂时未能检查新版本（离线或网络问题），不影响使用。"},
 "en": {"new": "Version v{v} is available (you have v{c}). {notes}", "update": "Update now",
   "snooze": "Remind me later", "skip": "Skip this version", "close": "Close",
   "daily": "Check daily", "weekly": "Check weekly", "off": "Never check",
   "uptodate": "You are on the latest version v{c}.",
   "failed": "Could not check for updates (offline or network issue); the app still works."},
}

def normalize_lang(lang):
    s = str(lang or "").replace("_", "-").lower()
    if s.startswith("en"): return "en"
    if "hans" in s or s in ("zh-cn", "zh-sg"): return "zh-Hans"
    return "zh-Hant"

def parse_version(v):
    parts = re.findall(r"\d+", str(v or "").split("-")[0].split("+")[0])
    nums = [int(p) for p in parts[:3]]
    return tuple(nums + [0] * (3 - len(nums)))

def is_newer(remote, current):
    return parse_version(remote) > parse_version(current)

def default_state_path(app_id=APP_ID):
    home = Path.home()
    if platform.system() == "Windows":
        base = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
    elif platform.system() == "Darwin":
        base = home / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    return base / app_id / "update_check.json"

def load_state(path=None):
    try:
        data = json.loads(Path(path or default_state_path()).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def save_state(state, path=None):
    try:
        p = Path(path or default_state_path())
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    return state

def should_check(state, now=None):
    now = time.time() if now is None else now
    freq = state.get("frequency", "daily")
    if freq == "off": return False
    if now < float(state.get("snooze_until") or 0): return False
    interval = 7 * 86400 if freq == "weekly" else 86400
    return now - float(state.get("last_check") or 0) >= interval

def fetch_version(url=VERSION_URL, opener=None):
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    open_fn = opener or urllib.request.urlopen
    with open_fn(req, timeout=TIMEOUT) as resp:
        data = json.loads(resp.read(65536).decode("utf-8"))
    return data if isinstance(data, dict) and data.get("version") else None

def check(current, force=False, state_path=None, fetcher=None, now=None, url=VERSION_URL):
    """回傳 dict: {status: update|uptodate|skipped|failed|deferred, version, url, notes}。永不拋例外。"""
    now = time.time() if now is None else now
    state = load_state(state_path)
    if not force and not should_check(state, now):
        return {"status": "deferred"}
    try:
        info = (fetcher or fetch_version)(url)
    except Exception:
        info = None
    state["last_check"] = now
    save_state(state, state_path)
    if not info:
        return {"status": "failed"}
    remote = str(info.get("version", ""))
    result = {"version": remote, "current": current,
              "url": str(info.get("url") or REPO_URL),
              "notes": info.get("notes") or {}, "released": info.get("released", "")}
    if not is_newer(remote, current):
        result["status"] = "uptodate"
    elif not force and state.get("skipped_version") == remote:
        result["status"] = "skipped"
    else:
        result["status"] = "update"
    return result

def message(info, lang="zh-Hant"):
    lang = normalize_lang(lang)
    s = STRINGS[lang]
    if info.get("status") == "update":
        notes = (info.get("notes") or {}).get(lang, "")
        return s["new"].format(v=info.get("version", ""), c=info.get("current", ""),
                               notes=notes).strip() + " " + info.get("url", REPO_URL)
    if info.get("status") == "uptodate":
        return s["uptodate"].format(c=info.get("current", ""))
    return s["failed"]

def snooze(state_path=None, now=None):
    now = time.time() if now is None else now
    state = load_state(state_path)
    state["snooze_until"] = now + SNOOZE_DAYS * 86400
    return save_state(state, state_path)

def skip_version(version, state_path=None):
    state = load_state(state_path)
    state["skipped_version"] = str(version)
    return save_state(state, state_path)

def set_frequency(freq, state_path=None):
    state = load_state(state_path)
    state["frequency"] = freq if freq in FREQUENCIES else "daily"
    return save_state(state, state_path)

def cli_check(current, lang="zh-Hant", state_path=None):
    """--check-update 即時檢查：印一行訊息＋連結。"""
    info = check(current, force=True, state_path=state_path)
    print(message(info, lang))
    return 0

def start_cli_notice(current, state_path=None):
    """背景檢查（唔阻主要功能）；完成後用 print_cli_notice_if_ready 印一行。"""
    q = queue.Queue()
    def work():
        try: q.put(check(current, state_path=state_path))
        except Exception: q.put({"status": "failed"})
    threading.Thread(target=work, daemon=True).start()
    return q

def print_cli_notice_if_ready(q, lang="zh-Hant"):
    try:
        info = q.get_nowait()
    except Exception:
        return False
    if info.get("status") == "update":
        print(message(info, lang))
        return True
    return False

def schedule_gui_check(root, current, lang_getter=None, state_path=None, delay=2.0):
    """GUI 啟動後延遲背景檢查；有新版喺底部顯示溫和 banner（非 modal）。
    喺主內容 pack 之前呼叫，先預留底部位置。任何失敗靜默。"""
    try:
        import tkinter as tk
        from tkinter import ttk
    except Exception:
        return None
    holder = ttk.Frame(root)
    holder.pack(side="bottom", fill="x")
    q = queue.Queue()
    def work():
        try:
            time.sleep(delay)
            q.put(check(current, state_path=state_path))
        except Exception:
            q.put({"status": "failed"})
    threading.Thread(target=work, daemon=True).start()
    def show(info):
        lang = normalize_lang(lang_getter() if lang_getter else "zh-Hant")
        s = STRINGS[lang]
        notes = (info.get("notes") or {}).get(lang, "")
        text = s["new"].format(v=info.get("version", ""), c=current, notes=notes).strip()
        bar = ttk.Frame(holder, padding=(12, 8)); bar.pack(fill="x")
        ttk.Label(bar, text=text, wraplength=760, justify="left").pack(side="left", fill="x", expand=True)
        def close(): bar.destroy()
        def do_snooze(): snooze(state_path); close()
        def do_skip(): skip_version(info.get("version", ""), state_path); close()
        def do_update():
            try: webbrowser.open(info.get("url") or REPO_URL)
            except Exception: pass
            close()
        freq_var = tk.StringVar(value=s[load_state(state_path).get("frequency", "daily")
                                         if load_state(state_path).get("frequency") in FREQUENCIES else "daily"])
        def on_freq(_e=None):
            for key in FREQUENCIES:
                if freq_var.get() == s[key]: set_frequency(key, state_path)
        box = ttk.Combobox(bar, textvariable=freq_var, state="readonly", width=12,
                           values=[s[k] for k in FREQUENCIES])
        box.bind("<<ComboboxSelected>>", on_freq); box.pack(side="right", padx=4, ipady=10)
        for label, fn in ((s["close"], close), (s["skip"], do_skip),
                          (s["snooze"], do_snooze), (s["update"], do_update)):
            ttk.Button(bar, text=label, command=fn).pack(side="right", padx=4, ipady=12)
    def poll():
        try:
            info = q.get_nowait()
        except Exception:
            try: root.after(500, poll)
            except Exception: pass
            return
        if info.get("status") == "update":
            try: show(info)
            except Exception: pass
    try: root.after(600, poll)
    except Exception: pass
    return holder
