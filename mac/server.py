#!/usr/bin/env python3
"""
PhoneDeck - the Mac side.

Watches which app is in front on your Mac, sends the matching button panel
to your phone, and runs the action when you tap a button.

You don't need to edit this file. Change your buttons in config.json.
"""
import asyncio
import json
import os
import plistlib
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import zlib
from pathlib import Path
from urllib.parse import quote

from aiohttp import web, WSMsgType

HERE = Path(__file__).resolve().parent
# The menu-bar app runs this from inside PhoneDeck.app (read-only), so it keeps your files elsewhere.
DATA = Path(os.environ.get("DECK_DATA") or HERE)
HOST_APP = os.environ.get("DECK_HOST_APP", "Terminal")  # the app macOS asks permissions for
CONFIG_FILE = DATA / "config.json"
WEB_DIR = HERE / "web" if (HERE / "web").is_dir() else HERE.parent / "web"  # built app: beside server.py; project: shared ../web
PIN_FILE = DATA / ".pin"
RECENT_FILE = DATA / ".recent.json"
RECENT_MAX = 16
ICON_DIR = DATA / ".icons"
PORT = int(os.environ.get("DECK_PORT", "8765"))
POLL_SECONDS = 0.35

APP_DIRS = [Path("/Applications"), Path("/System/Applications"), Path.home() / "Applications"]
# Extra places to find icons only (Finder, Spotlight); not listed on the Apps page.
ICON_ONLY_DIRS = [Path("/System/Library/CoreServices")]
# Other terminal apps, and apps that can run commands, are never offered by the deck.
# (Apple's Terminal is allowed, but only appears on the Recent page; see APPS_PAGE_HIDDEN.)
BLOCKED_APPS = {"iterm", "iterm2", "warp", "ghostty", "alacritty", "kitty", "wezterm", "hyper",
                "automator", "script editor", "shortcuts"}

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
    for iface in ("en0", "en1"):
        try:
            out = subprocess.run(["ipconfig", "getifaddr", iface],
                                 capture_output=True, text=True, timeout=2).stdout.strip()
            if out:
                return out
        except Exception:
            pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def scan_apps(dirs):
    """{name: path} of .app bundles in dirs and one folder level below (e.g. Utilities)."""
    found = {}
    for d in dirs:
        try:
            entries = list(d.iterdir())
        except OSError:
            continue
        for e in entries:
            if e.suffix == ".app":
                found.setdefault(e.stem, e)
            elif e.is_dir():
                try:
                    for sub in e.iterdir():
                        if sub.suffix == ".app":
                            found.setdefault(sub.stem, sub)
                except OSError:
                    pass
    return {n: p for n, p in found.items() if n.lower() not in BLOCKED_APPS}


# Shown on the Recent page (when you've used it) but never listed on the Apps page.
APPS_PAGE_HIDDEN = {"terminal"}


# Apps that come with other software rather than being opened by you (runtimes, installers, updaters).
NOT_USER_WORDS = ("uninstall", "updater", "update assistant", "crash report", "python launcher", "build applet",
                  "installer", "helper", "repair", "safe mode")
NOT_USER_NAMES = {"idle"}  # Python's editor, installed with Python


def is_user_app(name, path):
    """False for parts of an app rather than apps: uninstallers, background-only helpers, and the
    extras in a vendor folder (DaVinci Resolve/Fairlight Studio Utility.app, AE's Render Engine)."""
    low = name.lower()
    if low in NOT_USER_NAMES or low.startswith("install ") or any(w in low for w in NOT_USER_WORDS):
        return False
    folder = path.parent
    if folder not in APP_DIRS and (folder / f"{folder.name}.app").exists() and path.stem != folder.name:
        return False
    try:
        with open(path / "Contents" / "Info.plist", "rb") as f:
            return not plistlib.load(f).get("LSBackgroundOnly")
    except Exception:
        return True


def installed_apps():
    """Apps for the Apps page: what you'd open yourself, not helpers that come with them."""
    apps = {n: p for n, p in scan_apps(APP_DIRS).items()
            if n.lower() not in APPS_PAGE_HIDDEN and is_user_app(n, p)}
    return dict(sorted(apps.items(), key=lambda kv: kv[0].lower()))


ICON_JS = """ObjC.import('AppKit');
function run(argv) {
  var img = $.NSWorkspace.sharedWorkspace.iconForFile(argv[0]);
  var rep = $.NSBitmapImageRep.imageRepWithData(img.TIFFRepresentation);
  rep.representationUsingTypeProperties($.NSBitmapImageFileTypePNG, $()).writeToFileAtomically(argv[1], true);
}"""


def make_icon(app_path, out):
    """Render the app's icon exactly as macOS shows it now, as a 192px PNG."""
    ICON_DIR.mkdir(exist_ok=True)
    tmp = out.with_suffix(".tmp.png")
    # resolve(): Safari is a symlink, and its icon would get an alias arrow.
    subprocess.run(["osascript", "-l", "JavaScript", "-e", ICON_JS, str(app_path.resolve()), str(tmp)],
                   capture_output=True, timeout=20, check=True)
    subprocess.run(["sips", "-Z", "192", str(tmp), "--out", str(out)],
                   capture_output=True, timeout=20, check=True)
    tmp.unlink(missing_ok=True)


def _match(patterns, text):
    for pat in patterns:
        m = re.search(pat, text, re.M)
        if m:
            return m.group(1)
    return None


def front_app():
    """Return (bundle_id, name, bundle_path) of the app in front, using macOS's lsappinfo."""
    try:
        asn = subprocess.run(["lsappinfo", "front"], capture_output=True,
                             text=True, timeout=2).stdout.strip()
        if not asn:
            return None, None, None
        out = subprocess.run(["lsappinfo", "info", asn], capture_output=True,
                             text=True, timeout=2).stdout
        # Newer macOS prints `bundleID="…"`, older prints `"CFBundleIdentifier"="…"`.
        bundle = _match([r'bundleID="([^"]+)"', r'"CFBundleIdentifier"="([^"]+)"'], out)
        name = _match([r'^"([^"]+)" ASN', r'"LSDisplayName"="([^"]+)"'], out)
        path = _match([r'bundle path="([^"]+)"', r'"LSBundlePath"="([^"]+)"'], out)
        return bundle, name, path
    except Exception:
        return None, None, None


FINDER, DESKTOP = "com.apple.finder", "desktop"
FINDER_WINDOWS_JS = """ObjC.import('CoreGraphics');
function run() {
  var list = ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo(1 | 16, 0)));  // on screen, no desktop
  return list.filter(function (w) { return w.kCGWindowOwnerName === 'Finder' && w.kCGWindowLayer === 0; }).length;
}"""


def finder_has_windows():
    """True if a Finder window is open on screen (clicking the desktop also makes Finder the front app)."""
    try:
        out = subprocess.run(["osascript", "-l", "JavaScript", "-e", FINDER_WINDOWS_JS],
                             capture_output=True, text=True, timeout=2).stdout.strip()
        return out != "0"
    except Exception:
        return True  # can't tell: behave as before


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
            self.data = data
            self.error = None
            print("✅ config.json loaded")
        except Exception as e:
            self.error = f"config.json has a mistake: {e}"
            print("❌", self.error, "(keeping the last working version)")
        return True

    def layout_for(self, bundle, page=None, recent=((), ()), quit_mode=False, site=None):
        if page and page in self.data["pages"]:
            lay = self.data["pages"][page]
            if lay.get("recentApps"):
                open_apps, closed_apps = recent
                app_btn = lambda name: {"label": name, "app": name, "icon": "apps",
                                        "action": [{"type": "open", "app": name}, {"type": "back"}]}
                extra = []
                if open_apps:
                    # Quit mode: tapping an open app quits it instead of switching to it.
                    toggle = {"label": "Done" if quit_mode else "Quit Apps", "icon": "check" if quit_mode else "x",
                              "color": "#5a1d22", "action": {"type": "quitmode"}}
                    extra += [{"header": "Tap an app to quit it" if quit_mode else "Open"}, toggle]
                    extra += [quit_button(n) if quit_mode else app_btn(n) for n in open_apps]
                if closed_apps:
                    extra += [{"header": "Recently closed"}] + [app_btn(n) for n in closed_apps]
                if not extra:
                    extra = [{"header": "Apps you open and close on your Mac will show up here"}]
                lay = dict(lay, buttons=lay.get("buttons", []) + extra)
            if lay.get("allApps"):
                installed = installed_apps()
                # Hand-picked sections (Most used, Creative) hide apps that have been deleted.
                picked = [b for b in lay.get("buttons", []) if not b.get("app") or b["app"] in installed]
                lay = dict(lay, buttons=picked + [
                    {"label": name, "app": name,
                     "action": [{"type": "open", "app": name}, {"type": "back"}]}
                    for name in installed])
            return lay
        if site and site in self.data["sites"]:  # a web page with its own panel, e.g. Netflix
            lay = self.data["sites"][site]
            return dict(lay, buttons=lay.get("buttons", []) + [
                {"label": "Back", "icon": "arrow-left", "action": {"type": "back"}}])
        if bundle and bundle in self.data["apps"]:
            lay = self.data["apps"][bundle]
            # Every app panel gets a way back to the main panel and its other features.
            # Finder can't be quit, so its panel closes the window instead.
            return dict(lay, buttons=lay.get("buttons", []) + [CLOSE_WINDOW if bundle == FINDER else QUIT_FRONT_APP,
                {"label": "Back", "icon": "arrow-left", "action": {"type": "back"}}])
        return self.data["default"]


QUIT_FRONT_APP = {"label": "Quit App", "icon": "x", "color": "#5a1d22", "action": {"type": "quit"}}
CLOSE_WINDOW = {"label": "Close Window", "icon": "x", "color": "#5a1d22", "action": {"type": "keys", "keys": "cmd+w"}}


def quit_button(name):
    return {"label": name, "app": name, "icon": "apps", "color": "#5a1d22", "action": {"type": "quit", "app": name}}


def media_row(browser):
    """A row of media keys: they control whatever the browser is playing."""
    return [{"header": f"Playing in {browser}"},
            {"label": "Previous", "icon": "skip-back", "action": {"type": "media", "key": "previous"}},
            {"label": "Play / Pause", "icon": "play-pause", "color": "#1f3a5f", "action": {"type": "media", "key": "playpause"}},
            {"label": "Next", "icon": "skip-forward", "action": {"type": "media", "key": "next"}},
            {"label": "Mute", "icon": "volume-x", "action": {"type": "volume", "direction": "mute"}}]


# ---------------------------------------------------------------- actions

KEY_CODES = {
    "return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51,
    "backspace": 51, "escape": 53, "esc": 53, "forwarddelete": 117,
    "left": 123, "right": 124, "down": 125, "up": 126,
    "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97,
    "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111,
}
# shortcut: US keyboard layout key positions; other layouts may need their own table.
CHAR_CODES = {c: i for i, c in enumerate("asdfhgzxcv")}
CHAR_CODES.update({"b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19,
                   "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28,
                   "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "l": 37, "j": 38,
                   "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47,
                   "`": 50})
NAMED_CHARS = {"plus": "=", "minus": "-", "equals": "=", "comma": ",",
               "period": ".", "slash": "/", "backslash": "\\", "backtick": "`"}
FLAGS = {"cmd": 0x100000, "command": 0x100000, "shift": 0x20000,
         "opt": 0x80000, "option": 0x80000, "alt": 0x80000,
         "ctrl": 0x40000, "control": 0x40000}
FN_FLAG = 0x800000 | 0x200000  # arrows/nav keys carry these on a real keyboard (Mission Control needs it)


def as_quote(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def key_event(combo):
    """'cmd+shift+4' -> 'code:flags' for HID_JS."""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    if not parts:
        raise ValueError("empty key combo")
    key, mods = parts[-1], parts[:-1]
    unknown = [m for m in mods if m not in FLAGS]
    if unknown:
        raise ValueError(f"unknown modifier {unknown[0]!r} in {combo!r}")
    flags = 0
    for m in mods:
        flags |= FLAGS[m]
    if key in KEY_CODES:
        code = KEY_CODES[key]
        if 115 <= code <= 126:
            flags |= FN_FLAG
    else:
        if key == "plus":
            flags |= FLAGS["shift"]
        ch = NAMED_CHARS.get(key, key)
        if ch not in CHAR_CODES:
            raise ValueError(f"unknown key {key!r} in {combo!r}")
        code = CHAR_CODES[ch]
    return f"{code}:{flags}"


# Key presses and media keys are posted like a real keyboard (System Events keystrokes
# are ignored by system shortcuts such as ⇧⌘4 and ⌃↑, and never show the volume popup).
HID_JS = """ObjC.import('AppKit'); ObjC.import('CoreGraphics'); ObjC.import('ApplicationServices');
$.NSBundle.bundleWithPath('/System/Library/PrivateFrameworks/DisplayServices.framework').load;
ObjC.bindFunction('DisplayServicesGetBrightness', ['int', ['unsigned int', 'float *']]);
ObjC.bindFunction('DisplayServicesSetBrightness', ['int', ['unsigned int', 'float']]);
var STEP = 1 / 16;  // one press of a volume/brightness key
function media(code) {
  [0xa, 0xb].forEach(function (state) {
    var e = $.NSEvent.otherEventWithTypeLocationModifierFlagsTimestampWindowNumberContextSubtypeData1Data2(
      14, $.NSMakePoint(0, 0), state << 8, 0, 0, $(), 8, (code << 16) | (state << 8), -1);
    $.CGEventPost(0, e.performSelector('CGEvent'));
  });
}
function key(code, flags) {
  [true, false].forEach(function (down) {
    var e = $.CGEventCreateKeyboardEvent($.CGEventSourceCreate(1), code, down);
    $.CGEventSetFlags(e, flags);
    $.CGEventPost(0, e);
  });
}
function run(argv) {
  var mode = argv[0], d = $.CGMainDisplayID();
  if (mode === 'getbright') { var r = Ref(); $.DisplayServicesGetBrightness(d, r); return r[0]; }
  if (!$.AXIsProcessTrusted()) throw new Error('not allowed assistive access');
  if (mode === 'keys') argv.slice(1).forEach(function (p) { p = p.split(':'); key(+p[0], +p[1]); });
  if (mode === 'media') media(+argv[1]);
  // Sliders: land one key-step away, then press the key, so macOS shows its own popup.
  if (mode === 'volume') {
    var t = +argv[1] / 100, up = t >= STEP, app = Application.currentApplication();
    app.includeStandardAdditions = true;
    app.setVolume(null, { outputVolume: Math.round((up ? t - STEP : t + STEP) * 100) });
    media(up ? 0 : 1);
  }
  if (mode === 'brightness') {
    var b = Math.max(+argv[1] / 100, 0.01), bup = b >= STEP;
    $.DisplayServicesSetBrightness(d, bup ? b - STEP : b + STEP);
    media(bup ? 2 : 3);
  }
  return '';
}"""
# AirDrop the items selected in Finder, like right-click → Share → AirDrop.
# The AirDrop window belongs to this script, so it keeps running until you pick a device or cancel.
AIRDROP_JS = """ObjC.import('AppKit');
var done = false;
ObjC.registerSubclass({ name: 'DeckAirDropDelegate', protocols: ['NSSharingServiceDelegate'], methods: {
  'sharingService:didShareItems:': { types: ['void', ['id', 'id']], implementation: function () { done = true; } },
  'sharingService:didFailToShareItems:error:': { types: ['void', ['id', 'id', 'id']], implementation: function () { done = true; } }
}});
function run() {
  var sel = Application('Finder').selection();
  if (!sel.length) throw new Error('Select a file in Finder first, then tap AirDrop.');
  var urls = $.NSMutableArray.array;
  sel.forEach(function (item) {
    var url = $.NSURL.URLWithString(item.url());
    // Opening the file is what makes macOS ask "PhoneDeck would like to access files in your
    // Downloads folder" (Desktop, Documents and Downloads are protected per app).
    var h = $.NSFileHandle.fileHandleForReadingAtPath(url.path);
    if (h.isNil()) throw new Error("PhoneDeck isn't allowed to open files in that folder yet. Click Allow when the " +
      "Mac asks, or turn on PhoneDeck in System Settings → Privacy & Security → Files and Folders.");
    h.closeFile;
    urls.addObject(url);
  });
  var svc = $.NSSharingService.sharingServiceNamed($.NSSharingServiceNameSendViaAirDrop);
  if (svc.isNil() || !svc.canPerformWithItems(urls)) throw new Error("AirDrop can't send this. Check that Wi-Fi and " +
    "Bluetooth are on, and that AirDrop isn't set to Receiving Off in Control Center.");
  var app = $.NSApplication.sharedApplication;
  app.setActivationPolicy(1);  // accessory: can show a window, no Dock icon
  svc.delegate = $.DeckAirDropDelegate.alloc.init;
  app.activateIgnoringOtherApps(true);
  svc.performWithItems(urls);
  var end = Date.now() + 180000;  // give up after 3 minutes
  while (!done && Date.now() < end) $.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(0.2));
  return '';
}"""


async def airdrop():
    """Start AirDrop without blocking other buttons. Report errors that happen right away."""
    proc = await asyncio.create_subprocess_exec(
        "osascript", "-l", "JavaScript", "-e", AIRDROP_JS,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        _, err = await asyncio.wait_for(proc.communicate(), 2.5)
    except asyncio.TimeoutError:
        asyncio.create_task(proc.wait())  # window is open; let it finish on its own
        return
    if proc.returncode != 0:
        msg = err.decode(errors="ignore").strip()
        m = re.search(r"Error: (.*?)(?: \(-?\d+\))?$", msg)
        if "-1743" in msg or "Not authorized" in msg:
            msg = ("macOS blocked PhoneDeck from reading your Finder selection. Open System Settings → "
                   f"Privacy & Security → Automation and allow {HOST_APP} to control Finder.")
        elif m:
            msg = m.group(1)
        raise RuntimeError(msg)


MEDIA_KEYS = {"up": 0, "down": 1, "mute": 7, "brightness_up": 2, "brightness_down": 3,
              "playpause": 16, "next": 17, "previous": 18}

# Browsers that get Previous / Play-Pause / Next while they're playing something.
# Value: pieces of the path of the processes that play their sound.
MEDIA_BROWSERS = {"com.google.Chrome": ("/Google Chrome.app/",), "com.brave.Browser": ("/Brave Browser.app/",),
                  "com.apple.Safari": ("/Safari.app/", "/WebKit.framework/")}
MEDIA_GRACE = 300  # keep the buttons this many seconds after the sound stops, so you can resume


def playing_browsers():
    """Browsers making sound now. Chrome-type browsers hold a "Playing audio/video" sleep
    assertion; macOS's audio service also notes which process each sound is for."""
    out = subprocess.run(["pmset", "-g", "assertions"], capture_output=True, text=True, timeout=3).stdout
    pids = set(re.findall(r"pid (\d+)\([^)]*\): \S+ \S+ \w+ named: \"Playing (?:audio|video)\"", out))
    pids |= set(re.findall(r"Created for PID: (\d+)\.\s*\n\s*Resources:[^\n]*audio-out", out))
    if not pids:
        return set()
    ps = subprocess.run(["ps", "-o", "comm=", "-p", ",".join(pids)], capture_output=True, text=True).stdout
    return {b for b, parts in MEDIA_BROWSERS.items() if any(p in ps for p in parts)}


async def hid(*args):
    return await osa(HID_JS, "JavaScript", *map(str, args))


async def run(*cmd):
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await proc.communicate()
    if proc.returncode != 0:
        msg = err.decode(errors="ignore").strip() or f"exit code {proc.returncode}"
        if "1002" in msg or "not allowed" in msg.lower() or "assistive" in msg.lower():
            msg = ("macOS blocked the key press. Click the PhoneDeck icon in the Mac's menu bar → "
                   "Allow PhoneDeck to control your Mac." if HOST_APP == "PhoneDeck" else
                   "macOS blocked the key press. Open System Settings → Privacy & Security → "
                   f"Accessibility and turn on {HOST_APP}, then try again.")
        raise RuntimeError(msg)
    return out.decode(errors="ignore").strip()


async def osa(script, lang=None, *args):
    return await run("osascript", *(["-l", lang] if lang else []), "-e", script, *args)


# Quitting these would hide the desktop, stop PhoneDeck, or close the window PhoneDeck runs in.
NEVER_QUIT = {"com.apple.finder", "Finder", "app.phonedeck.mac", "PhoneDeck", "desktop"}
if HOST_APP == "Terminal":
    NEVER_QUIT |= {"com.apple.Terminal", "Terminal"}

# Asks the app to quit, like ⌘Q (it can still ask to save). Unlike AppleScript's "quit", this
# needs no "PhoneDeck wants to control …" permission for every app.
QUIT_JS = """ObjC.import('AppKit');
function run(argv) {
  var apps = $.NSWorkspace.sharedWorkspace.runningApplications, n = 0;
  for (var i = 0; i < apps.count; i++) {
    var a = apps.objectAtIndex(i), url = a.bundleURL;
    var stem = url.isNil() ? '' : url.lastPathComponent.js.replace(/\\.app$/, '');
    if ((a.bundleIdentifier.js === argv[0] || stem === argv[0]) && a.terminate) n++;
  }
  return n;
}"""


async def quit_app(target):
    if not target or target in NEVER_QUIT:
        raise ValueError("That app can't be quit from PhoneDeck")
    if await osa(QUIT_JS, "JavaScript", target) == "0":
        raise ValueError(f"{target} isn't open")


# ---------------------------------------------------------------- browsers and Netflix

# bundle id -> (AppleScript for the current tab's address, AppleScript to run JavaScript in it)
_CHROME = ('tell application id "{id}" to get URL of active tab of front window',
           'tell application id "{id}" to execute active tab of front window javascript {js}')
SCRIPTABLE_BROWSERS = {
    "com.google.Chrome": _CHROME, "com.brave.Browser": _CHROME,
    "com.apple.Safari": ('tell application id "{id}" to get URL of front document',
                         'tell application id "{id}" to do JavaScript {js} in front document'),
}
JS_OFF_HELP = {  # where each browser keeps the "Allow JavaScript from Apple Events" switch
    "com.apple.Safari": "In Safari: Settings → Advanced → Show features for web developers, then "
                        "Develop → Allow JavaScript from Apple Events.",
}


async def browser_osa(script):
    """Run AppleScript against a browser. (Not osa(): its errors are about Accessibility.)"""
    proc = await asyncio.create_subprocess_exec("osascript", "-e", script,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), 5)
    except asyncio.TimeoutError:
        proc.kill()
        raise RuntimeError("The browser didn't answer")
    if proc.returncode:
        raise RuntimeError(err.decode(errors="ignore").strip())
    return out.decode(errors="ignore").strip()


async def browser_js(bundle, body):
    """Run JavaScript in the browser's current tab. `body` is a function body that returns a string."""
    js = "(function(){try{" + body + "}catch(e){return 'ERR '+e}})()"
    try:
        out = await browser_osa(SCRIPTABLE_BROWSERS[bundle][1].format(id=bundle, js=as_quote(js)))
    except RuntimeError as e:
        msg = str(e)
        if "-1743" in msg or "Not authorized" in msg:
            raise RuntimeError("Allow PhoneDeck to control your browser: System Settings → Privacy & Security → "
                               "Automation → PhoneDeck.")
        if "JavaScript" in msg:
            raise RuntimeError("Turn on the browser's \"Allow JavaScript from Apple Events\" once. " +
                               JS_OFF_HELP.get(bundle, "In Chrome or Brave: View → Developer → Allow JavaScript "
                                                       "from Apple Events."))
        raise
    if out.startswith("ERR "):
        raise RuntimeError("Netflix's player isn't ready. Start playing something, then try again.")
    return out


# Netflix only draws its control bar after the mouse moves over the video.
SHOW_CONTROLS = ("var v=document.querySelector('video');if(v)v.dispatchEvent(new MouseEvent('mousemove',"
                 "{bubbles:true,clientX:200,clientY:200}));return 'ok';")


async def netflix(action):
    bundle, do = deck.bundle, action["do"]
    if bundle not in SCRIPTABLE_BROWSERS:
        raise ValueError("Play Netflix in Safari, Chrome or Brave to use this")
    if do in ("episodes", "next"):  # press the player's own button
        await browser_js(bundle, SHOW_CONTROLS)
        await asyncio.sleep(0.4)
        if await browser_js(bundle, f"var b=document.querySelector('[data-uia=\"control-{do}\"]');"
                                    "if(!b)return 'none';b.click();return 'ok';") != "ok":
            raise RuntimeError("Netflix only shows that button for series")


# ---------------------------------------------------------------- sliders (0-100)

RUNNING_JS = """ObjC.import('AppKit');
function run() {
  var a = $.NSWorkspace.sharedWorkspace.runningApplications, out = [];
  for (var i = 0; i < a.count; i++) {
    var x = a.objectAtIndex(i);
    if (x.activationPolicy == 0 && !x.bundleURL.isNil()) out.push([x.bundleIdentifier.js || '', x.bundleURL.path.js]);
  }
  return JSON.stringify(out);
}"""
MUSIC_IF_RUNNING = 'if application "Music" is running then tell application "Music" to '


async def _get_brightness():
    return float(await hid("getbright")) * 100


SLIDERS = {
    "volume": (lambda: osa("output volume of (get volume settings)"),
               lambda v: hid("volume", v)),
    "brightness": (_get_brightness, lambda v: hid("brightness", v)),
    # Only touches Music when it is already open, so a slider never launches it.
    "music": (lambda: osa(MUSIC_IF_RUNNING + "get sound volume"),
              lambda v: osa(MUSIC_IF_RUNNING + f"set sound volume to {v}")),
}


async def slider_value(control):
    try:
        return round(float(await SLIDERS[control][0]()))
    except Exception:
        return 50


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
        await hid("keys", *[key_event(c) for c in (combos if isinstance(combos, list) else [combos])])
    elif t == "text":
        await osa(f'tell application "System Events" to keystroke {as_quote(action["text"])}')
    elif t == "open":
        if action["app"].lower() in BLOCKED_APPS:
            raise ValueError("Terminal apps can't be opened from PhoneDeck")
        await run("open", "-a", action["app"])
    elif t == "url":
        await run("open", action["url"])
    elif t == "applescript":
        await osa(action["script"])
    elif t == "airdrop":
        await airdrop()
    elif t == "netflix":
        await netflix(action)
    elif t == "quit":  # an app from the Recent page, or else the app in front
        await quit_app(action.get("app") or deck.bundle)
    elif t == "quitmode":
        return ("quitmode", None)
    elif t == "media":
        await hid("media", MEDIA_KEYS[action["key"]])
    elif t == "volume":
        await hid("media", MEDIA_KEYS[action["direction"]])
    elif t == "wait":
        await asyncio.sleep(action.get("ms", 200) / 1000)
    elif t == "page":
        return ("page", action["to"])
    elif t == "back":
        return ("back", None)
    else:
        raise ValueError(f"unknown action type {t!r}")
    return None


# ---------------------------------------------------------------- server state

class Deck:
    def __init__(self):
        self.config = Config(CONFIG_FILE)
        self.config.reload_if_changed()
        self.clients = {}  # websocket -> {id, name, ip, since}
        self.bundle = None
        self.app_name = None
        self.page = None
        self.home = False  # True: show the main panel even though the app in front has its own
        self.quit_mode = False  # Recent page: tapping an open app quits it
        self.site = None  # a "sites" panel matching the browser's current page (e.g. Netflix)
        self.site_off = set()  # browsers that refused to tell PhoneDeck their page address
        self.pin = load_pin()
        self.slide_pending = {}
        self.slide_busy = set()
        self.slider_sent = {}  # (layout key, index) -> value the phone was last told
        self.media_seen = {}  # browser bundle id -> when it was last heard playing
        self.recent, self.closed = [], []  # [{bundle, name}], newest first
        self.running = None  # {name: bundle} of open apps; None until first checked
        try:
            saved = json.loads(RECENT_FILE.read_text())
            if isinstance(saved, list):  # older file: just the recent list
                saved = {"recent": saved}
            self.recent = saved.get("recent", [])[:RECENT_MAX]
            self.closed = saved.get("closed", [])[:RECENT_MAX]
        except Exception:
            pass

    def layout(self):
        bundle = None if self.home else self.bundle
        site = None if self.home else self.site
        lay = self.config.layout_for(bundle, self.page, self.recent_lists(), self.quit_mode, site)
        if not self.page and not site and bundle in self.media_active():
            lay = dict(lay, buttons=media_row(lay.get("title") or self.app_name) + lay.get("buttons", []))
        return lay

    def media_active(self):
        return {b for b, t in self.media_seen.items() if time.time() - t < MEDIA_GRACE}

    async def track_site(self):
        """While Safari/Chrome/Brave is in front, follow its tab: a page listed under "sites"
        in config.json (e.g. netflix.com/watch) gets its own panel."""
        while True:
            site, b = None, self.bundle
            if b in SCRIPTABLE_BROWSERS and b not in self.site_off and self.config.data["sites"]:
                try:
                    url = await browser_osa(SCRIPTABLE_BROWSERS[b][0].format(id=b))
                    site = next((k for k in self.config.data["sites"] if k in url), None)
                except Exception as e:
                    if "-1743" in str(e) or "Not authorized" in str(e):
                        self.site_off.add(b)
                        print(f"ℹ️  To get the Netflix panel, allow PhoneDeck to control {b}: System Settings → "
                              "Privacy & Security → Automation")
            if site != self.site:
                self.site = site
                await self.broadcast(await self.layout_message())
            await asyncio.sleep(1)

    async def track_media(self):
        """Show the media buttons on a browser's panel while it plays (and a little after)."""
        while True:
            before = self.media_active()
            try:
                for b in await asyncio.to_thread(playing_browsers):
                    self.media_seen[b] = time.time()
            except Exception:
                pass
            if self.media_active() != before and self.bundle in (before ^ self.media_active()):
                await self.broadcast(await self.layout_message())
            await asyncio.sleep(2)

    def has_app_panel(self):
        return bool(self.bundle) and self.bundle in self.config.data["apps"]

    def go_back(self):
        """Back from a page goes to the panel below it; back from an app panel goes to the main panel."""
        self.quit_mode = False
        if self.page:
            self.page = None
        elif self.has_app_panel():
            self.home = True

    def recent_lists(self):
        """(open apps by last use, recently closed newest first). The app in front is
        left out: tapping it would do nothing."""
        running = self.running or {}
        rank = {r["name"]: i for i, r in enumerate(self.recent)}
        open_apps = sorted((n for n, b in running.items() if b != self.bundle),
                           key=lambda n: (rank.get(n, len(rank)), n.lower()))
        closed = [c["name"] for c in self.closed if c["name"] not in running]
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
            if b.get("slider") in SLIDERS:
                out["slider"] = b["slider"]
                out["value"] = await slider_value(b["slider"])
                self.slider_sent[(self.layout_key(), len(buttons))] = out["value"]
                buttons.append(out)
                continue
            acts = b.get("action")
            acts = acts if isinstance(acts, list) else [acts or {}]
            app = b.get("app") or next((a.get("app") for a in acts if a.get("type") == "open"), None)
            if app:
                out["image"] = f"/icon/{quote(app)}.png?pin={self.pin}"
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
            bundle, name, path = await asyncio.to_thread(front_app)
            if bundle == FINDER and not await asyncio.to_thread(finder_has_windows):
                # Just the desktop: don't switch to Finder. If the last Finder window just
                # closed, leave the Finder panel for the main one.
                if self.bundle != FINDER:
                    bundle = None
                else:
                    bundle, name, path = DESKTOP, "Desktop", None
            if bundle and bundle != self.bundle:
                self.bundle, self.app_name, self.page, self.home = bundle, name, None, False
                self.remember(bundle, path)
                known = bundle in self.config.data["apps"]
                print(f"→ Now in front: {name}  [{bundle}]" +
                      ("" if known else "  (no panel yet, showing default)"))
                changed = True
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

    def remember(self, bundle, path):
        """Track recently used apps (only real, openable apps; never terminals)."""
        stem = Path(path).stem if path and path.endswith(".app") else None
        if not stem or (stem != "Finder" and stem not in scan_apps(APP_DIRS)):
            return  # loginwindow, Spotlight, Terminal (blocked), helpers…
        self.recent = [{"bundle": bundle, "name": stem}] + [r for r in self.recent if r["bundle"] != bundle]
        self.recent = self.recent[:RECENT_MAX]
        self.save_recent()

    def save_recent(self):
        try:
            RECENT_FILE.write_text(json.dumps({"recent": self.recent, "closed": self.closed}))
        except OSError:
            pass

    async def watch_installed(self):
        """Notice apps being installed or deleted: drop deleted ones from Recent and redraw
        the Apps/Recent page if it's showing (the Apps page itself is rebuilt on every draw)."""
        installed = None
        while True:
            now = set(scan_apps(APP_DIRS)) | {"Finder"}
            if installed is not None and now != installed:
                self.recent = [r for r in self.recent if r["name"] in now]
                self.closed = [c for c in self.closed if c["name"] in now]
                self.save_recent()
                page = self.config.data["pages"].get(self.page or "", {})
                if page.get("allApps") or page.get("recentApps"):
                    await self.broadcast(await self.layout_message())
            installed = now
            await asyncio.sleep(3)

    async def track_running(self):
        """Notice apps opening and closing; refresh the Recent page live."""
        while True:
            try:
                pairs = json.loads(await osa(RUNNING_JS, "JavaScript"))
            except Exception:
                await asyncio.sleep(2)
                continue
            allowed = scan_apps(APP_DIRS)
            now = {}
            for bundle, path in pairs:
                stem = Path(path).stem
                if path.endswith(".app") and (stem in allowed or stem == "Finder"):
                    now[stem] = bundle
            if self.running is not None and now != self.running:
                gone = False
                for name in self.running:
                    if name not in now:  # just closed
                        gone |= self.running[name] == self.bundle
                        self.closed = ([{"bundle": self.running[name], "name": name}] +
                                       [c for c in self.closed if c["name"] != name])
                self.closed = [c for c in self.closed if c["name"] not in now][:RECENT_MAX]
                self.running = now
                self.save_recent()
                page = self.config.data["pages"].get(self.page or "", {})
                if gone:  # the app whose panel was showing was quit from the computer: back to the main panel
                    self.bundle, self.app_name = DESKTOP, "Desktop"
                    self.home = False  # (a page like Recent stays open; Back then leads home)
                if gone or page.get("recentApps"):
                    await self.broadcast(await self.layout_message())
            self.running = now
            await asyncio.sleep(2)

    async def sync_sliders(self):
        """Follow volume/brightness changes made on the Mac itself (keys, Control Center)."""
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


ICON_LOCK = asyncio.Semaphore(4)  # the Apps page asks for ~90 icons at once


async def icon(request):
    if not secrets.compare_digest(request.query.get("pin", ""), deck.pin):
        raise web.HTTPForbidden()
    name = request.match_info["name"]
    path = scan_apps(APP_DIRS + ICON_ONLY_DIRS).get(name)
    if not path:
        raise web.HTTPNotFound()
    out = ICON_DIR / f"{name}.png"
    if not out.exists():
        async with ICON_LOCK:
            if not out.exists():
                try:
                    await asyncio.to_thread(make_icon, path, out)
                except Exception:
                    raise web.HTTPNotFound()
    return web.FileResponse(out, headers={"Cache-Control": "max-age=86400"})


async def on_startup(app):
    app["watcher"] = asyncio.create_task(deck.watch())
    app["slider_sync"] = asyncio.create_task(deck.sync_sliders())
    app["running"] = asyncio.create_task(deck.track_running())
    app["installed"] = asyncio.create_task(deck.watch_installed())
    app["media"] = asyncio.create_task(deck.track_media())
    app["site"] = asyncio.create_task(deck.track_site())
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
    print("  Keep this window open. Press Ctrl+C to stop.")
    print("==============================================\n")


def main():
    if sys.platform != "darwin":
        print("⚠️  This is meant to run on a Mac. App detection and key presses won't work here.")
    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/admin", admin_page)
    app.router.add_get("/admin/clients", admin_clients)
    app.router.add_post("/admin/disconnect", admin_disconnect)
    app.router.add_get("/icon/{name}.png", icon)
    app.router.add_static("/static/", WEB_DIR)
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    print_banner()
    web.run_app(app, host="0.0.0.0", port=PORT, print=None)


if __name__ == "__main__":
    main()
