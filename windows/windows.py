"""
All the Windows-specific parts of PhoneDeck: which app is in front, key presses,
volume, brightness, the Start-menu app list, and open windows.

Uses only ctypes (Win32) plus pycaw (volume) and screen-brightness-control.
It imports fine on other systems (for testing); the functions just aren't usable there.
"""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"

# ---------------------------------------------------------------- key names → virtual-key codes

MODIFIERS = {"ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B}
NAMED_KEYS = {
    "enter": 0x0D, "return": 0x0D, "tab": 0x09, "space": 0x20, "backspace": 0x08,
    "delete": 0x2E, "del": 0x2E, "escape": 0x1B, "esc": 0x1B, "insert": 0x2D,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "printscreen": 0x2C,
    # US keyboard punctuation (VK_OEM_*). "plus" is the =/+ key: Ctrl+Plus zooms in.
    "plus": 0xBB, "equals": 0xBB, "=": 0xBB, "minus": 0xBD, "-": 0xBD, "comma": 0xBC, ",": 0xBC,
    "period": 0xBE, ".": 0xBE, "slash": 0xBF, "/": 0xBF, "backslash": 0xDC, "\\": 0xDC,
    "backtick": 0xC0, "`": 0xC0, "semicolon": 0xBA, ";": 0xBA, "quote": 0xDE, "'": 0xDE,
    "[": 0xDB, "]": 0xDD,
}
NAMED_KEYS.update({f"f{i}": 0x6F + i for i in range(1, 25)})
MEDIA_KEYS = {"mute": 0xAD, "down": 0xAE, "up": 0xAF, "next": 0xB0, "previous": 0xB1,
              "stop": 0xB2, "playpause": 0xB3}
# Keys that need the "extended" flag, or Windows reads them as numpad keys.
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x2C, 0x5B,
            *MEDIA_KEYS.values()}
VOLUME_STEP = 2  # one press of a volume key moves Windows volume by 2%


def parse_combo(combo):
    """'ctrl+shift+n' -> [0x11, 0x10, 0x4E] (modifiers first)."""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    if combo.strip().endswith("++"):  # "ctrl++" means Ctrl and the plus key
        parts.append("plus")
    if not parts:
        raise ValueError("empty key combo")
    key, mods = parts[-1], parts[:-1]
    unknown = [m for m in mods if m not in MODIFIERS]
    if unknown:
        raise ValueError(f"unknown modifier {unknown[0]!r} in {combo!r}")
    if key in NAMED_KEYS:
        vk = NAMED_KEYS[key]
    elif len(key) == 1 and key.isalnum() and key.isascii():
        vk = ord(key.upper())
    else:
        raise ValueError(f"unknown key {key!r} in {combo!r}")
    return [MODIFIERS[m] for m in mods] + [vk]


# ---------------------------------------------------------------- Win32 setup

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    version = ctypes.WinDLL("version")
    dwmapi = ctypes.WinDLL("dwmapi")
    ULONG_PTR = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class MOUSEINPUT(ctypes.Structure):  # only here so INPUT has the right size
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    user32.EnumChildWindows.argtypes = [wintypes.HWND, WNDENUMPROC, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindow.restype = wintypes.HWND
    user32.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.PostMessageW.argtypes = [wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.SendInput.argtypes = [ctypes.c_uint, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = ctypes.c_uint
    user32.MapVirtualKeyW.argtypes = [ctypes.c_uint, ctypes.c_uint]
    user32.MapVirtualKeyW.restype = ctypes.c_uint
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                    ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    version.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    version.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    version.VerQueryValueW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p),
                                       ctypes.POINTER(ctypes.c_uint)]
    dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]

KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x1, 0x2, 0x4
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: don't flash a console for PowerShell


# ---------------------------------------------------------------- keyboard

def _key_input(vk, up, unicode_char=None):
    inp = INPUT(type=1)  # INPUT_KEYBOARD
    if unicode_char is not None:
        inp.u.ki = KEYBDINPUT(0, ord(unicode_char), KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0), 0, 0)
    else:
        flags = (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0)
        inp.u.ki = KEYBDINPUT(vk, user32.MapVirtualKeyW(vk, 0), flags, 0, 0)
    return inp


def _send(inputs):
    arr = (INPUT * len(inputs))(*inputs)
    if user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT)) != len(inputs):
        raise RuntimeError("Windows blocked the key press. If the app in front is running as "
                           "administrator, start PhoneDeck as administrator too.")


def press(vks):
    """Hold the keys down in order, then release them in reverse (like a real shortcut)."""
    _send([_key_input(vk, False) for vk in vks] + [_key_input(vk, True) for vk in reversed(vks)])


def send_keys(combos):
    for combo in combos:
        press(parse_combo(combo))


def type_text(text):
    _send([_key_input(0, up, ch) for ch in text for up in (False, True)])


def media(name):
    press([MEDIA_KEYS[name]])


def lock():
    user32.LockWorkStation()


# ---------------------------------------------------------------- windows and processes

# Names people know, for programs whose file description says something else.
FRIENDLY = {"explorer.exe": "File Explorer", "conhost.exe": "Command Prompt", "cmd.exe": "Command Prompt",
            "openconsole.exe": "Terminal", "windowsterminal.exe": "Terminal",
            "powershell.exe": "Windows PowerShell", "pwsh.exe": "PowerShell",
            "msedge.exe": "Microsoft Edge", "code.exe": "Visual Studio Code"}
# Shell pieces that are "windows" but not apps.
NOT_APPS = {"desktop", "applicationframehost.exe", "searchhost.exe", "searchapp.exe", "startmenuexperiencehost.exe",
            "shellexperiencehost.exe", "lockapp.exe", "textinputhost.exe", "systemsettingsbroker.exe",
            "widgets.exe", "shellhost.exe"}


def _pid(hwnd):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _exe_path(pid):
    h = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return None
    finally:
        kernel32.CloseHandle(h)


def _uwp_exe(frame_hwnd, frame_pid):
    """Store apps (Calculator, Photos…) live inside ApplicationFrameHost; find the real app."""
    found = []

    def cb(child, _):
        pid = _pid(child)
        if pid != frame_pid:
            found.append(_exe_path(pid))
            return False
        return True
    user32.EnumChildWindows(frame_hwnd, WNDENUMPROC(cb), 0)
    return found[0] if found else None


@lru_cache(maxsize=512)
def display_name(path):
    exe = Path(path).name.lower()
    if exe in FRIENDLY:
        return FRIENDLY[exe]
    try:
        size = version.GetFileVersionInfoSizeW(path, None)
        if size:
            data = ctypes.create_string_buffer(size)
            version.GetFileVersionInfoW(path, 0, size, data)
            ptr, length = ctypes.c_void_p(), ctypes.c_uint()
            if version.VerQueryValueW(data, "\\VarFileInfo\\Translation", ctypes.byref(ptr), ctypes.byref(length)):
                lang, cp = (ctypes.c_ushort * 2).from_address(ptr.value)
                key = f"\\StringFileInfo\\{lang:04x}{cp:04x}\\FileDescription"
                if version.VerQueryValueW(data, key, ctypes.byref(ptr), ctypes.byref(length)) and length.value:
                    name = ctypes.wstring_at(ptr.value, length.value).strip("\0 ").strip()
                    if name:
                        return name
    except Exception:
        pass
    return Path(path).stem


def _window_app(hwnd):
    """(exe in lower case, friendly name, full path) for a window, or None."""
    pid = _pid(hwnd)
    path = _exe_path(pid)
    if path and Path(path).name.lower() == "applicationframehost.exe":
        path = _uwp_exe(hwnd, pid)
    if not path:
        return None
    exe = Path(path).name.lower()
    if exe in NOT_APPS:
        return None
    return exe, display_name(path), path


# The desktop and the taskbar belong to explorer.exe, but they aren't File Explorer windows.
SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}


def front_app():
    """(exe, name, path) of the app in front, e.g. ('chrome.exe', 'Google Chrome', 'C:\\…'),
    or ('desktop', 'Desktop', None) when the desktop or taskbar has the focus."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    cls = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, cls, 64)
    if cls.value in SHELL_CLASSES:
        return ("desktop", "Desktop", None)
    return _window_app(hwnd)


def front_title():
    """Title of the window in front, e.g. 'Netflix - Google Chrome'."""
    hwnd = user32.GetForegroundWindow()
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def _is_app_window(hwnd):
    if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):  # GW_OWNER: dialogs, popups
        return False
    if user32.GetWindowLongW(hwnd, -20) & 0x80:  # WS_EX_TOOLWINDOW
        return False
    cloaked = ctypes.c_int(0)  # hidden Store-app windows and other virtual desktops
    dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
    if cloaked.value:
        return False
    n = user32.GetWindowTextLengthW(hwnd)
    if not n:
        return False
    title = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, title, n + 1)
    return title.value != "Program Manager"  # the desktop itself


def app_windows():
    """{name: {exe, path, hwnd}} for every app with a normal window open (like the taskbar)."""
    hwnds = []
    user32.EnumWindows(WNDENUMPROC(lambda h, _: hwnds.append(h) or True), 0)
    apps = {}
    for h in hwnds:
        if _is_app_window(h):
            info = _window_app(h)
            if info and info[1] not in apps:
                apps[info[1]] = {"exe": info[0], "path": info[2], "hwnd": h}
    return apps


def close_app(exe):
    """Ask every window of a program to close, like clicking its X (it can still ask to save).
    Returns how many windows were asked. Never touches the desktop or the taskbar."""
    hwnds = []
    user32.EnumWindows(WNDENUMPROC(lambda h, _: hwnds.append(h) or True), 0)
    cls = ctypes.create_unicode_buffer(64)
    n = 0
    for h in hwnds:
        user32.GetClassNameW(h, cls, 64)
        if cls.value in SHELL_CLASSES or not _is_app_window(h):
            continue
        info = _window_app(h)
        if info and info[0] == exe:
            user32.PostMessageW(h, 0x0010, 0, 0)  # WM_CLOSE
            n += 1
    return n


def activate(hwnd):
    """Bring a window to the front. Windows only lets the foreground app do this, so
    borrow its input queue for a moment."""
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    fg = user32.GetForegroundWindow()
    fg_thread = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    me = kernel32.GetCurrentThreadId()
    attached = bool(fg_thread) and fg_thread != me and user32.AttachThreadInput(me, fg_thread, True)
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(me, fg_thread, False)


# ---------------------------------------------------------------- installed apps (Start menu)

def start_apps():
    """[{Name, AppID}] for everything in the Start menu, Store apps included."""
    out = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command",
         "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"],
        capture_output=True, timeout=30, creationflags=NO_WINDOW)
    data = json.loads(out.stdout.decode("utf-8", errors="ignore") or "[]")
    return data if isinstance(data, list) else [data]


def launch_app_id(app_id):
    os.startfile("shell:AppsFolder\\" + app_id)


def pinned_apps():
    """{name: .lnk path} of apps pinned to the taskbar (the Windows version of the Dock)."""
    folder = Path(os.environ.get("APPDATA", "")) / "Microsoft/Internet Explorer/Quick Launch/User Pinned/TaskBar"
    return {p.stem: p for p in sorted(folder.glob("*.lnk"))} if folder.is_dir() else {}


def start_file(target):
    os.startfile(str(target))


# ---------------------------------------------------------------- volume and brightness
# COM objects must stay on the thread that created them, so all of it runs on one worker thread.

def _com_init():
    for mod in ("comtypes", "pythoncom"):
        try:
            __import__(mod).CoInitialize()
        except Exception:
            pass


COM = ThreadPoolExecutor(max_workers=1, initializer=_com_init, thread_name_prefix="com")


def _endpoint():
    from ctypes import POINTER, cast
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    speakers = AudioUtilities.GetSpeakers()  # asked each time: headphones may have been plugged in
    ep = getattr(speakers, "EndpointVolume", None)  # newer pycaw
    if ep is None:
        ep = cast(speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None), POINTER(IAudioEndpointVolume))
    return ep


def playing_programs():
    """Program names (chrome.exe…) that are making sound right now, from the Windows volume mixer."""
    from pycaw.pycaw import AudioUtilities
    return {s.Process.name().lower() for s in AudioUtilities.GetAllSessions()
            if s.Process and s.State == 1}  # 1 = AudioSessionStateActive


def get_volume():
    return round(_endpoint().GetMasterVolumeLevelScalar() * 100)


def set_volume_with_flyout(target):
    """Land one key-step away, then press the volume key, so Windows shows its own volume flyout."""
    target = max(0, min(100, int(target)))
    up = target >= VOLUME_STEP
    _endpoint().SetMasterVolumeLevelScalar((target - VOLUME_STEP if up else target + VOLUME_STEP) / 100, None)
    media("up" if up else "down")


def get_brightness():
    import screen_brightness_control as sbc
    value = sbc.get_brightness(display=0)
    return value[0] if isinstance(value, list) else value


def set_brightness(value):
    import screen_brightness_control as sbc
    sbc.set_brightness(max(1, int(value)), display=0)
