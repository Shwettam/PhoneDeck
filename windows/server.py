#!/usr/bin/env python3
"""
PhoneDeck - the Windows side.

Watches which app is in front on your PC, sends the matching button panel
to your phone, and runs the action when you tap a button.

You don't need to edit this file. Change your buttons in config.json.
"""
import asyncio
import json
import re
import os
import secrets
import shutil
import socket
import sys
import time
import zlib
from pathlib import Path
from urllib.parse import quote

from aiohttp import web, WSMsgType

import windows as win

# PhoneDeck.exe unpacks web/ and the default config.json into a temporary folder (_MEIPASS) and
# keeps your own files in %APPDATA%\PhoneDeck. Run as a script, everything stays in this folder.
FROZEN = getattr(sys, "frozen", False)
HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
DATA = Path(os.environ.get("DECK_DATA") or (Path(os.environ.get("APPDATA", HERE)) / "PhoneDeck" if FROZEN else HERE))
DATA.mkdir(parents=True, exist_ok=True)
CONFIG_FILE = DATA / "config.json"
if not CONFIG_FILE.exists():
    shutil.copy(HERE / "config.json", CONFIG_FILE)
WEB_DIR = HERE / "web" if (HERE / "web").is_dir() else HERE.parent / "web"  # built app: beside server.py; project: shared ../web
# Bundled app icons (web/icons/<name>.png): Mac icons for apps on both systems, web logos for Windows-only ones.
ICONS = {f.stem: f.name for f in (WEB_DIR / "icons").glob("*.png")}
PIN_FILE = DATA / ".pin"
RECENT_FILE = DATA / ".recent.json"
RECENT_MAX = 16
PORT = int(os.environ.get("DECK_PORT", "8765"))
POLL_SECONDS = 0.35
START_APPS_REFRESH = 15  # seconds between re-reading the Start menu (picks up installs and uninstalls)

# Terminals: shown on the Recent page (when you've used them) but never on the Apps page.
TERMINALS = {"command prompt", "windows powershell", "powershell", "terminal", "windows terminal"}
TERMINAL_EXES = {"cmd.exe", "conhost.exe", "openconsole.exe", "windowsterminal.exe", "powershell.exe", "pwsh.exe"}
# Apps that can run scripts or change the system: never offered by the deck.
BLOCKED_APPS = {"windows powershell ise", "windows powershell ise (x86)", "power automate",
                "task scheduler", "registry editor"}
BLOCKED_EXES = {"powershell_ise.exe", "pad.console.host.exe", "regedit.exe"}
# Start-menu entries that aren't apps.
JUNK_WORDS = ("uninstall", "readme", "read me", "release notes", "documentation", "help", "website",
              "license", "manual", "what's new",
              # runtimes, dev tools and maintenance entries that come with other software
              "python", "idle (", "module docs", "node.js", "git bash", "git cmd", "git gui", "java",
              "command prompt for", "native tools", "developer powershell", "installer", "updat", "crash",
              "safe mode", "repair", "redistributable", "runtime", "sdk", "debug")
JUNK_TARGETS = (".url", ".txt", ".chm", ".pdf", ".htm", ".html", ".rtf")
CREATIVE_WORDS = ("adobe", "photoshop", "premiere", "after effects", "illustrator", "lightroom", "indesign",
                  "audition", "davinci", "resolve", "blender", "figma", "canva", "clipchamp", "paint",
                  "photos", "krita", "gimp", "obs studio", "audacity", "capcut", "affinity", "media player",
                  "snipping tool", "inkscape", "fl studio", "ableton", "cinema 4d", "unity", "unreal")

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


# ---------------------------------------------------------------- helpers

def load_pin():
    if PIN_FILE.exists():
        pin = PIN_FILE.read_text().strip()
        if pin:
            return pin
    pin = f"{secrets.randbelow(10**6):06d}"
    PIN_FILE.write_text(pin)
    return pin


def local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def initials(name):
    """'Google Chrome' -> 'GC', 'Photoshop' -> 'Ph': shown on app tiles."""
    words = [w for w in name.replace("-", " ").split() if w[:1].isalnum()]
    if len(words) >= 2:
        return (words[0][0] + words[1][0]).upper()
    return (words[0][:2].capitalize() if words else "?")


def icon_url(name):
    """'Microsoft Word' / 'Word', 'Adobe Photoshop 2026' -> the bundled icon, or None."""
    key = re.sub(r"^(microsoft|windows) |\s*\(.*?\)|\s+[\d.]+$", "", name.lower()).strip()
    return f"/static/icons/{quote(ICONS[key])}" if key in ICONS else None


def is_blocked(name="", exe=""):
    return name.lower() in BLOCKED_APPS or exe.lower() in BLOCKED_EXES


class StartMenu:
    """The installed apps, read from the Start menu (refreshed every couple of minutes)."""

    def __init__(self):
        self.apps = {}  # name -> AppID
        self.read_at = 0

    def refresh(self):
        apps = {}
        for entry in win.start_apps():
            name, app_id = (entry.get("Name") or "").strip(), entry.get("AppID") or ""
            low = name.lower()
            if (not name or is_blocked(name) or any(w in low for w in JUNK_WORDS)
                    or app_id.lower().endswith(JUNK_TARGETS) or app_id.lower().startswith("http")):
                continue
            apps.setdefault(name, app_id)
        self.apps, self.read_at = apps, time.time()

    def stale(self):
        return time.time() - self.read_at > START_APPS_REFRESH

    def find(self, name):
        low = name.lower()
        return next((i for n, i in self.apps.items() if n.lower() == low), None)

    def listed(self):
        """Names for the Apps page: alphabetical, terminals left out."""
        return sorted((n for n in self.apps if n.lower() not in TERMINALS), key=str.lower)


start_menu = StartMenu()


# ---------------------------------------------------------------- config

class Config:
    def __init__(self, path):
        self.path = path
        self.mtime = None
        self.data = {"default": {"title": "PhoneDeck", "buttons": []}, "apps": {}, "pages": {}}
        self.error = None

    def reload_if_changed(self):
        try:
            m = self.path.stat().st_mtime
        except FileNotFoundError:
            self.error = "config.json is missing"
            return False
        if m == self.mtime:
            return False
        self.mtime = m
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            data.setdefault("default", {"title": "PhoneDeck", "buttons": []})
            data.setdefault("apps", {})
            data.setdefault("pages", {})
            data.setdefault("sites", {})
            # Panels are matched by program name (chrome.exe), whatever the case in the file.
            data["apps"] = {k.lower(): v for k, v in data["apps"].items()}
            self.data = data
            self.error = None
            print("✅ config.json loaded")
        except Exception as e:
            self.error = f"config.json has a mistake: {e}"
            print("❌", self.error, "(keeping the last working version)")
        return True

    def layout_for(self, app_id, page=None, recent=((), ()), quit_mode=False, site=None):
        if page and page in self.data["pages"]:
            lay = self.data["pages"][page]
            extra = []
            if lay.get("recentApps"):
                open_apps, closed_apps = recent
                if open_apps:
                    # Quit mode: tapping an open app closes it instead of switching to it.
                    toggle = {"label": "Done" if quit_mode else "Quit Apps", "icon": "check" if quit_mode else "x",
                              "color": "#5a1d22", "action": {"type": "quitmode"}}
                    extra += [{"header": "Tap an app to close it" if quit_mode else "Open"}, toggle]
                    extra += [quit_button(a) if quit_mode else app_button(a["name"], a.get("path")) for a in open_apps]
                if closed_apps:
                    extra += [{"header": "Recently closed"}] + [app_button(a["name"], a.get("path")) for a in closed_apps]
                if not extra:
                    extra = [{"header": "Apps you open and close on your PC will show up here"}]
            if lay.get("pinnedApps"):
                pinned = [n for n in win.pinned_apps() if not is_blocked(n)]
                if pinned:
                    extra += [{"header": "Pinned to taskbar"}] + [app_button(n) for n in pinned]
            if lay.get("creativeApps"):
                creative = [n for n in start_menu.listed() if any(w in n.lower() for w in CREATIVE_WORDS)]
                if creative:
                    extra += [{"header": "Creative"}] + [app_button(n) for n in creative]
            if lay.get("allApps"):
                extra += [{"header": "All apps"}] + [app_button(n) for n in start_menu.listed()]
            return dict(lay, buttons=lay.get("buttons", []) + extra) if extra else lay
        if site and site in self.data["sites"]:  # a web page with its own panel, e.g. Netflix
            lay = self.data["sites"][site]
            return dict(lay, buttons=lay.get("buttons", []) + [
                {"label": "Back", "icon": "arrow-left", "action": {"type": "back"}}])
        if app_id and app_id in self.data["apps"]:
            lay = self.data["apps"][app_id]
            # Every app panel gets a way back to the main panel and its other features.
            return dict(lay, buttons=lay.get("buttons", []) + [
                # File Explorer's panel closes the window, like Finder's on the Mac.
                CLOSE_WINDOW if app_id == "explorer.exe" else QUIT_FRONT_APP,
                {"label": "Back", "icon": "arrow-left", "action": {"type": "back"}}])
        return self.data["default"]


# Browsers that get Previous / Play-Pause / Next while they're playing something.
MEDIA_BROWSERS = {"chrome.exe", "msedge.exe", "brave.exe", "firefox.exe"}
MEDIA_GRACE = 300  # keep the buttons this many seconds after the sound stops, so you can resume


def media_row(browser):
    """A row of media keys: they control whatever the browser is playing."""
    return [{"header": f"Playing in {browser}"},
            {"label": "Previous", "icon": "skip-back", "action": {"type": "media", "key": "previous"}},
            {"label": "Play / Pause", "icon": "play-pause", "color": "#1f3a5f", "action": {"type": "media", "key": "playpause"}},
            {"label": "Next", "icon": "skip-forward", "action": {"type": "media", "key": "next"}},
            {"label": "Mute", "icon": "volume-x", "action": {"type": "volume", "direction": "mute"}}]


QUIT_FRONT_APP = {"label": "Quit App", "icon": "x", "color": "#5a1d22", "action": {"type": "quit"}}
CLOSE_WINDOW = {"label": "Close Window", "icon": "x", "color": "#5a1d22", "action": {"type": "keys", "keys": "ctrl+w"}}
# Closing these would stop PhoneDeck (it runs in a console window). File Explorer is fine:
# close_app only closes its folder windows, never the desktop or the taskbar.
NEVER_QUIT = TERMINAL_EXES | {"desktop", "phonedeck.exe"}


def quit_button(app):
    return {"label": app["name"], "app": app["name"], "icon": "apps", "color": "#5a1d22",
            "action": {"type": "quit", "exe": app["exe"]}}


async def quit_app(exe):
    if not exe or exe in NEVER_QUIT:
        raise ValueError("That app can't be closed from PhoneDeck")
    if not await asyncio.to_thread(win.close_app, exe):
        raise ValueError("That app has no open windows")


def app_button(name, path=None):
    action = {"type": "open", "app": name}
    if path:
        action["path"] = path
    return {"label": name, "app": name, "icon": "apps", "action": [action, {"type": "back"}]}


# ---------------------------------------------------------------- actions

async def com(fn, *args):
    """Run volume/brightness work on the COM thread."""
    return await asyncio.get_running_loop().run_in_executor(win.COM, fn, *args)


async def open_app(name, path=None):
    """Switch to the app if it's open; otherwise start it."""
    exe = Path(path).name if path else ""
    if is_blocked(name, exe):
        raise ValueError(f"{name} can't be opened from PhoneDeck")
    windows = await asyncio.to_thread(win.app_windows)
    if name in windows:
        return await asyncio.to_thread(win.activate, windows[name]["hwnd"])
    if start_menu.stale():
        await asyncio.to_thread(start_menu.refresh)
    app_id = start_menu.find(name)
    if app_id:
        return await asyncio.to_thread(win.launch_app_id, app_id)
    pinned = win.pinned_apps()
    if name in pinned:
        return await asyncio.to_thread(win.start_file, pinned[name])
    target = path or name  # e.g. a program path from Recent, or "notepad"
    try:
        await asyncio.to_thread(win.start_file, target)
    except OSError:
        raise RuntimeError(f"Couldn't find {name} on this PC")


async def do_action(action):
    """Returns ('page', name) / ('back', None) for navigation, else None."""
    if isinstance(action, list):
        nav = None
        for a in action:
            nav = await do_action(a) or nav
        return nav

    t = action.get("type")
    if t == "keys":
        combos = action["keys"]
        win.send_keys(combos if isinstance(combos, list) else [combos])
    elif t == "text":
        win.type_text(action["text"])
    elif t == "open":
        await open_app(action["app"], action.get("path"))
    elif t == "url":  # web pages and Windows links like ms-settings:
        await asyncio.to_thread(win.start_file, action["url"])
    elif t == "volume":
        win.media(action["direction"])  # up / down / mute: shows the Windows volume flyout
    elif t == "quit":  # an app from the Recent page, or else the app in front
        await quit_app(action.get("exe") or deck.app_id)
    elif t == "quitmode":
        return ("quitmode", None)
    elif t == "media":
        win.media(action["key"])  # playpause / next / previous / stop
    elif t == "lock":
        win.lock()
    elif t == "wait":
        await asyncio.sleep(action.get("ms", 200) / 1000)
    elif t == "page":
        return ("page", action["to"])
    elif t == "back":
        return ("back", None)
    else:
        raise ValueError(f"unknown action type {t!r}")
    return None


# ---------------------------------------------------------------- sliders (0-100)

SLIDERS = {
    "volume": (lambda: com(win.get_volume), lambda v: com(win.set_volume_with_flyout, v)),
    "brightness": (lambda: com(win.get_brightness), lambda v: com(win.set_brightness, v)),
}


async def slider_value(control):
    try:
        return round(float(await SLIDERS[control][0]()))
    except Exception:
        return 50


async def check_sliders():
    """Drop sliders this PC can't do (e.g. brightness on a desktop monitor)."""
    for control in list(SLIDERS):
        try:
            await SLIDERS[control][0]()
        except Exception as e:
            print(f"ℹ️  {control} slider hidden: not available on this PC ({e.__class__.__name__})")
            SLIDERS.pop(control)


# ---------------------------------------------------------------- server state

class Deck:
    def __init__(self):
        self.config = Config(CONFIG_FILE)
        self.config.reload_if_changed()
        self.clients = {}  # websocket -> {id, name, ip, since}
        self.app_id = None  # program in front, e.g. "chrome.exe"
        self.app_name = None
        self.page = None
        self.home = False  # True: show the main panel even though the app in front has its own
        self.quit_mode = False  # Recent page: tapping an open app closes it
        self.site = None  # a "sites" panel matching the browser window's title (e.g. Netflix)
        self.pin = load_pin()
        self.slide_pending = {}
        self.slide_busy = set()
        self.slider_sent = {}  # (layout key, index) -> value the phone was last told
        self.media_seen = {}  # browser program -> when it was last heard playing
        self.recent, self.closed = [], []  # [{id, name, path}], newest first
        self.running = None  # {name: {exe, path, hwnd}} of open apps; None until first checked
        try:
            saved = json.loads(RECENT_FILE.read_text(encoding="utf-8"))
            self.recent = saved.get("recent", [])[:RECENT_MAX]
            self.closed = saved.get("closed", [])[:RECENT_MAX]
        except Exception:
            pass

    def layout(self):
        app_id = None if self.home else self.app_id
        site = None if self.home else self.site
        lay = self.config.layout_for(app_id, self.page, self.recent_lists(), self.quit_mode, site)
        if not self.page and not site and app_id in self.media_active():
            lay = dict(lay, buttons=media_row(lay.get("title") or self.app_name) + lay.get("buttons", []))
        if any(b.get("slider") and b["slider"] not in SLIDERS for b in lay.get("buttons", [])):
            lay = dict(lay, buttons=[b for b in lay["buttons"] if not b.get("slider") or b["slider"] in SLIDERS])
        return lay

    def media_active(self):
        return {b for b, t in self.media_seen.items() if time.time() - t < MEDIA_GRACE}

    async def track_media(self):
        """Show the media buttons on a browser's panel while it plays (and a little after)."""
        while True:
            before = self.media_active()
            try:
                for exe in (await com(win.playing_programs)) & MEDIA_BROWSERS:
                    self.media_seen[exe] = time.time()
            except Exception:
                pass
            if self.media_active() != before and self.app_id in (before ^ self.media_active()):
                await self.broadcast(await self.layout_message())
            await asyncio.sleep(2)

    def has_app_panel(self):
        return bool(self.app_id) and self.app_id in self.config.data["apps"]

    def go_back(self):
        """Back from a page goes to the panel below it; back from an app panel goes to the main panel."""
        self.quit_mode = False
        if self.page:
            self.page = None
        elif self.has_app_panel():
            self.home = True

    def recent_lists(self):
        """(open apps by last use, recently closed newest first). The app in front is left out."""
        running = self.running or {}
        rank = {r["name"]: i for i, r in enumerate(self.recent)}
        open_apps = sorted(({"name": n, "path": w["path"], "exe": w["exe"]} for n, w in running.items() if w["exe"] != self.app_id),
                           key=lambda a: (rank.get(a["name"], len(rank)), a["name"].lower()))
        closed = [c for c in self.closed if c["name"] not in running]
        return open_apps, closed

    def layout_key(self):
        """Fingerprint of the buttons on screen, so a tap meant for an old layout is ignored."""
        lay = self.layout()
        raw = json.dumps([lay.get("title"), lay.get("buttons", [])], sort_keys=True, ensure_ascii=False)
        return format(zlib.crc32(raw.encode()), "x")

    async def layout_message(self):
        lay = self.layout()
        buttons = []
        for b in lay.get("buttons", []):
            if b.get("header"):
                buttons.append({"header": b["header"]})
                continue
            out = {k: b.get(k) for k in ("label", "icon", "color", "image") if b.get(k) is not None}
            if b.get("slider"):
                out["slider"] = b["slider"]
                out["value"] = await slider_value(b["slider"])
                self.slider_sent[(self.layout_key(), len(buttons))] = out["value"]
                buttons.append(out)
                continue
            acts = b.get("action")
            acts = acts if isinstance(acts, list) else [acts or {}]
            app = b.get("app") or next((a.get("app") for a in acts if a.get("type") == "open"), None)
            if app and icon_url(app):
                out["image"] = icon_url(app)
            elif b.get("app"):
                out["mono"] = initials(b["app"])  # no icon: the app's initials
            buttons.append(out)
        return {
            "type": "layout",
            "title": lay.get("title") or self.app_name or "PhoneDeck",
            "app": self.app_name,
            "columns": lay.get("columns", 4),
            "inPage": self.page is not None,
            "canBack": self.page is not None or (self.has_app_panel() and not self.home),
            # On the main panel while an app with its own panel is in front: offer a way back to it.
            "returnTo": self.app_name if (self.home and not self.page and self.has_app_panel()) else None,
            "fit": bool(lay.get("recentApps")),  # never scroll: oldest entries drop off instead
            "key": self.layout_key(),
            "buttons": buttons,
        }

    async def send(self, ws, msg):
        try:
            await ws.send_json(msg)
        except Exception:
            self.clients.pop(ws, None)

    async def broadcast(self, msg):
        for ws in list(self.clients):
            await self.send(ws, msg)

    async def toast(self, text, level="info"):
        await self.broadcast({"type": "toast", "text": text, "level": level})

    async def watch(self):
        while True:
            changed = False
            if self.config.reload_if_changed():
                changed = True
                if self.config.error:
                    await self.toast(self.config.error, "error")
            try:
                front = await asyncio.to_thread(win.front_app)
            except Exception:
                front = None
            if front and front[0] == "desktop":
                # Just the desktop/taskbar: don't switch to File Explorer. If you were on the
                # File Explorer panel (its last window just closed), go to the main panel.
                front = front if self.app_id == "explorer.exe" else None
            if front and front[0] != self.app_id:
                exe, name, path = front
                self.app_id, self.app_name, self.page, self.home = exe, name, None, False
                self.remember(exe, name, path)
                known = exe in self.config.data["apps"]
                print(f"→ Now in front: {name}  [{exe}]" + ("" if known else "  (no panel yet, showing default)"))
                changed = True
            # Browsers show the page title in the window title ("Netflix - Google Chrome").
            site = None
            if self.app_id in MEDIA_BROWSERS and self.config.data["sites"]:
                title = await asyncio.to_thread(win.front_title)
                site = next((k for k in self.config.data["sites"] if k in title), None)
            if site != self.site:
                self.site, changed = site, True
            if changed:
                await self.broadcast(await self.layout_message())
            await asyncio.sleep(POLL_SECONDS)

    async def slide(self, index, value, key):
        """Set a slider. While one change is running, only the newest value is kept."""
        buttons = self.layout().get("buttons", [])
        if key != self.layout_key() or not (0 <= index < len(buttons)):
            return
        control = buttons[index].get("slider")
        if control not in SLIDERS:
            return
        try:
            self.slide_pending[control] = max(0, min(100, int(value)))
        except (TypeError, ValueError):
            return
        if control in self.slide_busy:
            return
        self.slide_busy.add(control)
        try:
            while control in self.slide_pending:
                await SLIDERS[control][1](self.slide_pending.pop(control))
        except Exception as e:
            print("❌", control, "→", e)
            await self.toast(str(e), "error")
        finally:
            self.slide_busy.discard(control)

    def remember(self, exe, name, path):
        """Track recently used apps (never blocked apps or bits of the Windows shell)."""
        if is_blocked(name, exe) or exe in win.NOT_APPS:
            return
        self.recent = [{"id": exe, "name": name, "path": path}] + [r for r in self.recent if r["name"] != name]
        self.recent = self.recent[:RECENT_MAX]
        self.save_recent()

    def save_recent(self):
        try:
            RECENT_FILE.write_text(json.dumps({"recent": self.recent, "closed": self.closed}), encoding="utf-8")
        except OSError:
            pass

    async def track_running(self):
        """Notice apps opening and closing; refresh the Recent page live."""
        while True:
            try:
                windows = await asyncio.to_thread(win.app_windows)
            except Exception:
                await asyncio.sleep(2)
                continue
            now = {n: w for n, w in windows.items() if not is_blocked(n, w["exe"])}
            if self.running is not None and set(now) != set(self.running):
                gone = False
                for name, w in self.running.items():
                    if name not in now:  # just closed
                        gone |= w["exe"] == self.app_id
                        self.closed = ([{"id": w["exe"], "name": name, "path": w["path"]}] +
                                       [c for c in self.closed if c["name"] != name])
                self.closed = [c for c in self.closed if c["name"] not in now][:RECENT_MAX]
                self.running = now
                self.save_recent()
                page = self.config.data["pages"].get(self.page or "", {})
                if gone:  # the app whose panel was showing was quit from the computer: back to the main panel
                    self.app_id, self.app_name = "desktop", "Desktop"
                    self.home = False  # (a page like Recent stays open; Back then leads home)
                if gone or page.get("recentApps"):
                    await self.broadcast(await self.layout_message())
            self.running = now
            await asyncio.sleep(2)

    async def refresh_start_menu(self):
        """Re-read the Start menu. When apps were installed or uninstalled, drop the removed
        ones from Recent and redraw the Apps/Recent page if it's showing."""
        while True:
            before = set(start_menu.apps)
            try:
                await asyncio.to_thread(start_menu.refresh)
            except Exception as e:
                print("ℹ️  Couldn't read the Start menu:", e)
            if before and set(start_menu.apps) != before:
                self.prune_uninstalled()
                page = self.config.data["pages"].get(self.page or "", {})
                if any(page.get(k) for k in ("allApps", "creativeApps", "pinnedApps", "recentApps")):
                    await self.broadcast(await self.layout_message())
            await asyncio.sleep(START_APPS_REFRESH)

    def prune_uninstalled(self):
        def installed(entry):
            return start_menu.find(entry["name"]) or (entry.get("path") and Path(entry["path"]).exists())
        self.recent = [r for r in self.recent if installed(r)]
        self.closed = [c for c in self.closed if installed(c)]
        self.save_recent()

    async def sync_sliders(self):
        """Follow volume/brightness changes made on the PC itself (keys, quick settings)."""
        while True:
            await asyncio.sleep(1)
            if not self.clients:
                continue
            key = self.layout_key()
            sliders = [(i, b["slider"]) for i, b in enumerate(self.layout().get("buttons", []))
                       if b.get("slider") in SLIDERS]
            if not sliders:
                continue
            values = await asyncio.gather(*(slider_value(c) for _, c in sliders))
            changed = {}
            for (i, control), v in zip(sliders, values):
                if control in self.slide_busy or control in self.slide_pending:
                    continue  # the phone is moving this slider right now
                if self.slider_sent.get((key, i)) != v:
                    self.slider_sent[(key, i)] = changed[i] = v
            if changed and key == self.layout_key():
                await self.broadcast({"type": "values", "key": key, "values": changed})

    async def press(self, index, key):
        if key != self.layout_key():
            return  # the screen changed under the finger
        buttons = self.layout().get("buttons", [])
        if not (0 <= index < len(buttons)):
            return
        btn = buttons[index]
        action = btn.get("action")
        if not action:
            return
        try:
            nav = await do_action(action)
        except Exception as e:
            print("❌", btn.get("label"), "→", e)
            await self.toast(str(e), "error")
            return
        if nav:
            kind, target = nav
            if kind == "page":
                if target not in self.config.data["pages"]:
                    await self.toast(f'No page called "{target}" in config.json', "error")
                    return
                self.page, self.quit_mode = target, False
            elif kind == "quitmode":
                self.quit_mode = not self.quit_mode
            else:
                self.go_back()
            await self.broadcast(await self.layout_message())


deck = Deck()

# ---------------------------------------------------------------- web routes

# ---------------------------------------------------------------- security: who's connected

MAX_PIN_TRIES, LOCKOUT_SECONDS = 5, 60
pin_failures = {}  # ip -> (wrong tries, blocked until)


def locked_out(ip):
    return pin_failures.get(ip, (0, 0))[1] > time.time()


def wrong_pin(ip):
    tries = pin_failures.get(ip, (0, 0))[0] + 1
    pin_failures[ip] = (0, time.time() + LOCKOUT_SECONDS) if tries >= MAX_PIN_TRIES else (tries, 0)
    if tries >= MAX_PIN_TRIES:
        print(f"🚫 {ip} entered a wrong PIN {tries} times: blocked for {LOCKOUT_SECONDS} s")


def device_name(request, data):
    """The phone sends its model (Chrome's client hints); otherwise guess from the browser."""
    name = str(data.get("device") or "")[:40].strip()
    if name:
        return name
    ua = request.headers.get("User-Agent", "")
    m = re.search(r"Android [\d.]+; ([^;)]+)", ua)
    if m and m.group(1).strip() != "K":  # newer Chrome hides the model as "K"
        return m.group(1).strip()
    return "Android phone" if "Android" in ua else "iPhone" if "iPhone" in ua else "Browser"


# ---------------------------------------------------------------- link over the internet
# Many shared Wi-Fi networks (campus, office, hotel) don't let devices reach each other. A free Cloudflare
# tunnel gives an https link that works anyway: the phone and this computer both only connect out.
TUNNEL_BIN = next((str(p) for p in (HERE / "cloudflared", HERE / "cloudflared.exe") if p.exists()), None) \
    or shutil.which("cloudflared")
TUNNEL_URL = re.compile(rb"https://[a-z0-9-]+\.trycloudflare\.com")
tunnel_url = None


async def run_tunnel():
    global tunnel_url
    if not TUNNEL_BIN or os.environ.get("DECK_TUNNEL") == "0":
        return
    while True:
        try:  # (shares this console on Windows, so closing the window stops it too)
            proc = await asyncio.create_subprocess_exec(
                TUNNEL_BIN, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{PORT}",
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
        except OSError as e:
            print("ℹ️  Couldn't start the internet link:", e)
            return
        try:
            async for line in proc.stderr:
                m = TUNNEL_URL.search(line)
                if m and tunnel_url != m.group().decode():
                    tunnel_url = m.group().decode()
                    print_banner()  # the QR code now uses the internet link
            await proc.wait()
        finally:
            if proc.returncode is None:
                proc.terminate()
        tunnel_url = None
        await asyncio.sleep(15)  # offline, or Cloudflare unreachable: try again


def phone_url():
    """The internet link when it's up (works on any network), else the same-Wi-Fi link."""
    lan = f"http://{local_ip()}:{PORT}/?pin={deck.pin}"
    return f"{tunnel_url}/?pin={deck.pin}" if tunnel_url else lan


def client_ip(request):
    # Through the internet link every request arrives from this computer; Cloudflare passes on the real
    # address. Only trusted on requests that really come from the local tunnel, so nobody can fake it.
    if request.remote in ("127.0.0.1", "::1") and "Cf-Connecting-Ip" in request.headers:
        return request.headers["Cf-Connecting-Ip"]
    return request.remote


def new_pin():
    """Kicked-out phones remember the old PIN, so a disconnect also changes it."""
    deck.pin = f"{secrets.randbelow(10**6):06d}"
    PIN_FILE.write_text(deck.pin)
    print_banner()  # prints the new link and QR code


def is_local(request):
    # Only this computer may manage phones. The custom header stops other websites
    # in your browser from sending these requests.
    return client_ip(request) in ("127.0.0.1", "::1") and (
        request.method == "GET" or request.headers.get("X-PhoneDeck") == "1")


async def admin_clients(request):
    if not is_local(request):
        raise web.HTTPForbidden()
    return web.json_response({"url": phone_url(),
                              "phones": list(deck.clients.values())})


async def admin_disconnect(request):
    if not is_local(request):
        raise web.HTTPForbidden()
    target = request.query.get("id")  # one phone, or all of them when no id is given
    for ws, info in list(deck.clients.items()):
        if target in (None, info["id"]):
            print(f"🔒 Disconnected {info['name']} ({info['ip']})")
            deck.clients.pop(ws, None)
            await ws.close(code=4001, message=b"disconnected")
    new_pin()
    return web.json_response({"ok": True})


ADMIN_PAGE = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>PhoneDeck: connected phones</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>body{font-family:system-ui,sans-serif;max-width:560px;margin:40px auto;padding:0 16px;color:#222}
li{display:flex;justify-content:space-between;align-items:center;padding:12px 0;border-bottom:1px solid #ddd}
button{padding:8px 14px;border-radius:8px;border:1px solid #c33;background:#fff;color:#c33;cursor:pointer}
small{color:#666} code{background:#f2f2f2;padding:2px 6px;border-radius:4px}</style></head><body>
<h1>Connected phones</h1><ul id="list"></ul>
<p>Phone link: <code id="url"></code></p>
<p><small>Disconnecting also changes the PIN, so that phone can't get back in by itself.
To connect your own phone again, open the new link above.</small></p>
<script>
function load() {
  fetch('/admin/clients').then(function (r) { return r.json(); }).then(function (d) {
    document.getElementById('url').textContent = d.url;
    var list = document.getElementById('list'); list.innerHTML = '';
    if (!d.phones.length) list.innerHTML = '<li>No phone connected</li>';
    d.phones.forEach(function (p) {
      var li = document.createElement('li'), b = document.createElement('button');
      li.textContent = p.name + ' · ' + p.ip + ' · since ' + p.since;
      b.textContent = 'Disconnect';
      b.onclick = function () {
        fetch('/admin/disconnect?id=' + p.id, { method: 'POST', headers: { 'X-PhoneDeck': '1' } }).then(load);
      };
      li.appendChild(b); list.appendChild(li);
    });
  });
}
load(); setInterval(load, 2000);
</script></body></html>"""


async def admin_page(request):
    if not is_local(request):
        raise web.HTTPForbidden()
    return web.Response(text=ADMIN_PAGE, content_type="text/html")


async def ws_handler(request):
    ws = web.WebSocketResponse(heartbeat=20)
    await ws.prepare(request)
    authed = False
    ip = client_ip(request)
    async for msg in ws:
        if msg.type != WSMsgType.TEXT:
            continue
        try:
            data = json.loads(msg.data)
        except ValueError:
            continue
        kind = data.get("type")
        if not authed:
            if locked_out(ip):
                await ws.send_json({"type": "auth", "ok": False, "locked": True})
                await ws.close()
            elif kind == "hello" and secrets.compare_digest(str(data.get("pin", "")), deck.pin):
                authed = True
                pin_failures.pop(ip, None)
                info = {"id": secrets.token_hex(4), "name": device_name(request, data),
                        "ip": ip, "since": time.strftime("%H:%M")}
                deck.clients[ws] = info
                await deck.send(ws, {"type": "auth", "ok": True})
                await deck.send(ws, await deck.layout_message())
                print(f"📱 Phone connected: {info['name']} ({info['ip']})")
            else:
                wrong_pin(ip)
                await ws.send_json({"type": "auth", "ok": False})
                await ws.close()
            continue
        if kind == "press":
            await deck.press(int(data.get("index", -1)), data.get("key"))
        elif kind == "slide":
            asyncio.create_task(deck.slide(int(data.get("index", -1)), data.get("value", 0), data.get("key")))
        elif kind == "back":
            deck.go_back()
            await deck.broadcast(await deck.layout_message())
        elif kind == "app":  # back to the panel of the app in front
            deck.page, deck.home = None, False
            await deck.broadcast(await deck.layout_message())
    if ws in deck.clients:
        deck.clients.pop(ws, None)
        print("📱 Phone disconnected")
    return ws


async def index(request):
    return web.FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-store"})


async def on_startup(app):
    await check_sliders()
    app["watcher"] = asyncio.create_task(deck.watch())
    app["slider_sync"] = asyncio.create_task(deck.sync_sliders())
    app["running"] = asyncio.create_task(deck.track_running())
    app["start_menu"] = asyncio.create_task(deck.refresh_start_menu())
    app["media"] = asyncio.create_task(deck.track_media())
    app["tunnel"] = asyncio.create_task(run_tunnel())


async def on_cleanup(app):
    app["tunnel"].cancel()  # stops cloudflared too


def print_banner():
    url = phone_url()
    print("\n==============================================")
    print("  PhoneDeck is running")
    print("==============================================")
    print(f"  On your phone, open:  {url}")
    print(f"  (PIN: {deck.pin})")
    if tunnel_url:  # (this line must not start with "open:": the Mac app reads the link from that line)
        print(f"  Same Wi-Fi link, faster if your network allows it:  http://{local_ip()}:{PORT}/?pin={deck.pin}")
    try:
        import qrcode
        qr = qrcode.QRCode(border=1)
        qr.add_data(url)
        qr.make()
        print("\n  Or scan this with your phone's camera:\n")
        qr.print_ascii(invert=True)
    except Exception:
        pass
    print(f"  See or disconnect phones: http://localhost:{PORT}/admin")
    print(f"  Your buttons file: {CONFIG_FILE}")
    print("  Keep this window open. Press Ctrl+C to stop.")
    print("==============================================\n")


def main():
    if not win.IS_WINDOWS:
        print("⚠️  This is meant to run on Windows. App detection and key presses won't work here.")
    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/admin", admin_page)
    app.router.add_get("/admin/clients", admin_clients)
    app.router.add_post("/admin/disconnect", admin_disconnect)
    app.router.add_static("/static/", WEB_DIR)
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    print_banner()
    web.run_app(app, host="0.0.0.0", port=PORT, print=None)


if __name__ == "__main__":
    main()
