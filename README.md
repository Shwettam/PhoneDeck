# PhoneDeck

**Put your old or spare phone to work as a wireless Stream Deck for your Mac or Windows PC.**

**[Website and one-click download → shwettam.github.io/PhoneDeck-Website](https://shwettam.github.io/PhoneDeck-Website/)**

[![Downloads](https://img.shields.io/github/downloads/Shwettam/PhoneDeck/total?label=downloads)](https://github.com/Shwettam/PhoneDeck/releases)
[![Latest release](https://img.shields.io/github/v/release/Shwettam/PhoneDeck?label=latest)](https://github.com/Shwettam/PhoneDeck/releases/latest)

PhoneDeck shows a grid of big buttons on your phone. The buttons change by themselves to match the app you're using
on your computer: Chrome buttons while you browse, Premiere Pro buttons while you edit, Netflix controls while you watch.
Any phone works, Android or iPhone, with nothing to install on it: the deck is a web page in the phone's browser.

## Download

The easiest way: open the **[PhoneDeck website](https://shwettam.github.io/PhoneDeck-Website/)** and click **Download**. It picks the right file
for your computer (Mac or Windows) in one click, and shows a short video of PhoneDeck in action.

Or download the file directly:

| Computer | File | Install |
|---|---|---|
| **Mac** (Apple Silicon, macOS 12+) | [PhoneDeck.dmg](https://github.com/Shwettam/PhoneDeck/releases/latest/download/PhoneDeck.dmg) | Open it, drag **PhoneDeck** onto **Applications** |
| **Windows** 10 / 11 | [PhoneDeck.exe](https://github.com/Shwettam/PhoneDeck/releases/latest/download/PhoneDeck.exe) | Double-click it. Nothing to install |

Nothing else is needed: no Python, no developer tools.

> **First open:** the files aren't signed by Apple or Microsoft yet, so the system warns you once.
> **Mac:** System Settings → Privacy & Security → **Open Anyway**.
> **Windows:** "Windows protected your PC" → **More info** → **Run anyway**.

## Get started

1. Start PhoneDeck on your computer.
   - **Mac:** a grid icon appears in the menu bar. Click it to see the QR code.
   - **Windows:** a window opens with the QR code. Keep it open while you use PhoneDeck.
2. Connect the phone to the internet. Any Wi‑Fi or mobile data works, including campus, office and hotel Wi‑Fi
   that keeps devices apart: PhoneDeck links them through a secure Cloudflare connection.
3. Scan the QR code with the phone's camera. The deck opens in the phone's browser. Tap once to go full screen.
4. Allow the one-time permission so the buttons can press keys:
   - **Mac:** System Settings → Privacy & Security → **Accessibility** → switch on **PhoneDeck**.
     If your Mac's firewall is on, PhoneDeck also asks for your password once to let the phone connect.
   - **Windows:** when the Firewall asks, tick **Private networks** and click **Allow**.

## What it does

- **Follows the app in front.** About 30 apps on each system have their own panel (browsers, VS Code, Office, Adobe,
  DaVinci Resolve, Spotify, WhatsApp…). Every other app gets the main panel.
- **Apps page.** Every app installed on *that* computer, with its real icon. It updates live as you install or remove
  apps, and leaves out uninstallers, updaters, helpers and developer runtimes (Python, Node.js, Git…).
- **Recent page.** Apps that are open and apps you just closed. Tap to switch or reopen; a **Quit Apps** mode closes them.
- **Sliders** for volume and brightness that stay in sync with the computer's own keys.
- **Media row.** While a browser plays sound, its panel gets Previous / Play-Pause / Next / Mute.
- **Netflix panel.** Play/Pause, ±10 s, Skip Intro, Full Screen and volume (on Mac also Episodes and Next Episode).
- **Themes.** Dark, Light, Black & white and Coder, from the palette button on the phone.
- **Portrait and landscape**, laid out to fit any phone.
- **Works on any network.** The QR code uses a private https link through Cloudflare's free tunnel, so it works even
  where devices can't see each other. On home Wi‑Fi, the faster same‑Wi‑Fi link is shown too.

## How it works (architecture)

PhoneDeck is a small client–server system. A Python server on the computer watches which app is in front,
picks that app's buttons from `config.json` and pushes them to the phone over a WebSocket. The phone is a
plain web page that draws the buttons and sends back which one was tapped. The server then performs the
action through an OS-specific layer (macOS or Windows).

```mermaid
flowchart LR
    subgraph Phone["📱 Phone (any browser)"]
        UI["web/index.html<br/>button grid · sliders · themes<br/>vanilla JS, no framework"]
    end

    subgraph Net["Connection"]
        LAN["Same Wi‑Fi<br/>ws://computer:8765"]
        CF["Cloudflare quick tunnel<br/>wss://…trycloudflare.com"]
    end

    subgraph Computer["💻 Computer"]
        Server["server.py<br/>Python · asyncio · aiohttp<br/>PIN auth · layouts · actions"]
        Config[("config.json<br/>buttons per app<br/>hot-reloaded")]
        subgraph OS["OS layer"]
            Mac["macOS<br/>lsappinfo · JXA / CGEvent HID keys<br/>NSWorkspace · AppleScript"]
            Win["Windows<br/>Win32 via ctypes · SendInput<br/>Core Audio (pycaw) · WMI"]
        end
        Shell["Menu-bar app (Swift) / PhoneDeck.exe<br/>starts the server, shows the QR code"]
    end

    UI <-->|JSON over WebSocket| LAN & CF
    LAN & CF <--> Server
    Config --> Server
    Server --> Mac & Win
    Shell --> Server
```

**What happens when you use it**

```mermaid
sequenceDiagram
    participant P as Phone
    participant S as server.py
    participant O as OS layer
    P->>S: open link from QR code, then {hello, PIN}
    S-->>P: {auth ok} + layout for the app in front
    loop every 0.35 s
        S->>O: which app is in front?
    end
    O-->>S: user switched to Chrome
    S-->>P: {layout: Chrome panel, key}
    P->>S: {press: button 4, key}
    S->>S: check the key (ignore taps meant for an old layout)
    S->>O: run the action (e.g. press ⌘T)
    O-->>S: done, or an error
    S-->>P: {toast} only if something went wrong
```

- **Layouts** are pushed by the server; the phone never decides what a button does. It only sends the
  button's index plus a fingerprint (CRC32) of the layout it was showing, so a tap that lands just as the
  screen changes is ignored instead of firing the wrong action.
- **Sliders** (volume, brightness) stream about 12 updates a second while dragging; the server applies only
  the newest value, and pushes changes made on the computer itself back to the phone.
- **The Apps and Recent pages** are built live from the system: installed apps (Applications folders or the
  Start menu, filtered to skip uninstallers, updaters and runtimes) and running windows.
- **Connections:** the QR code uses an https link through a Cloudflare quick tunnel, so it works even on
  networks that keep devices apart; on home Wi‑Fi the faster direct link is offered too.

**How a release reaches users**

```mermaid
flowchart LR
    Tag["git push tag v1.x"] --> GA["GitHub Actions"]
    GA --> WinJob["windows-latest<br/>PyInstaller → PhoneDeck.exe<br/>(+ cloudflared)"]
    GA --> MacJob["macos-latest<br/>swiftc menu-bar app + bundled Python<br/>+ cloudflared → PhoneDeck.dmg"]
    WinJob & MacJob --> Rel["GitHub Release"]
    Rel --> Site["Website (GitHub Pages)<br/>/releases/latest/download/…"]
    Rel --> Readme["README download links"]
```

### Tech stack

| Part | Built with |
|---|---|
| Phone UI | HTML, CSS, vanilla JavaScript (old-browser-safe), WebSocket, home-screen web-app tags |
| Server | Python 3, `asyncio`, `aiohttp` (HTTP + WebSocket), `qrcode` |
| macOS layer | `lsappinfo`, JXA/AppleScript, CGEvent HID key events, NSWorkspace, DisplayServices |
| Windows layer | Win32 API via `ctypes` (SendInput, EnumWindows), Core Audio via `pycaw`, WMI brightness |
| Mac app | Swift (AppKit menu-bar app), bundled relocatable Python (python-build-standalone) |
| Windows app | PyInstaller one-file executable |
| Networking | LAN WebSocket, Cloudflare quick tunnel (`cloudflared`) |
| CI/CD | GitHub Actions → GitHub Releases; website on GitHub Pages |

### Engineering highlights

- **Real-time, app-aware UI:** the server detects the front app (and even the open web page, e.g. Netflix)
  and pushes a matching panel within a fraction of a second.
- **Cross-platform with one phone UI:** platform-neutral server logic, with a thin OS layer per platform.
- **Works on restrictive networks:** a Cloudflare tunnel bridges client-isolated Wi‑Fi; requests through it
  keep the visitor's real address, so the computer-only admin endpoints stay private.
- **Secure by design:** 6-digit PIN with constant-time comparison, per-address lockout after 5 wrong tries,
  localhost-only admin with a CSRF header, and an allow-list of actions (no shell commands).
- **Zero-setup installs:** the Mac app ships its own checksum-pinned Python and walks a new user through the
  Accessibility and firewall permissions; the Windows exe needs nothing installed.
- **Reproducible releases:** one tag builds and publishes both platforms, and the website always serves the
  latest version.

## Security

- A **6-digit PIN** is needed to connect (it's built into the QR code).
- The phone can only press the buttons in your `config.json`. There's no way to run commands, and terminals,
  script editors and automation tools are never offered.
- See and disconnect phones from the Mac's menu bar or `http://localhost:8765/admin` on the computer.
  Disconnecting changes the PIN.
- After 5 wrong PINs, that address is locked out for 60 seconds.
- The internet link is a random, unlisted address that changes every time PhoneDeck starts, and it still needs the PIN.
  To turn it off, start PhoneDeck with `DECK_TUNNEL=0`.

## Change the buttons

All buttons live in one file, `config.json` (Mac: menu bar → **Edit buttons (config.json)…**; Windows:
`%APPDATA%\PhoneDeck`). Changes show on the phone a second after you save. No restart needed.

The full button reference is in the [Mac guide](mac/README.md) and the [Windows guide](windows/README.md).

## Make the phone a dedicated deck

Put the phone on a stand, keep it plugged in, then:

- **Android:** turn on Developer options → **Stay awake**, add the page with Chrome's **⋮ → Add to Home screen**,
  and lock the phone to it with **App pinning**.
- **iPhone:** set Settings → Display & Brightness → **Auto-Lock → Never**, add the page with Safari's
  **Share → Add to Home Screen**, and lock the phone to it with **Guided Access** (Settings → Accessibility).

## Run it from the source code

Only needed if you want to change PhoneDeck itself. To just use it, [download it](#download).

```
git clone https://github.com/Shwettam/PhoneDeck.git
```

**Mac** (needs Python 3; if it's missing, macOS offers to install Apple's developer tools)
1. Open the `PhoneDeck/mac` folder and double-click **Start PhoneDeck.command**
   (or run `./"Start PhoneDeck.command"` in Terminal).
2. The first run sets up its own Python packages, which takes about a minute. Then it prints a QR code.
3. Allow **Terminal** under System Settings → Privacy & Security → **Accessibility**, so the buttons can press keys.

**Windows** (needs Python 3 from [python.org](https://www.python.org/downloads/windows/), with **Add python.exe to PATH** ticked)
1. Open the `PhoneDeck\windows` folder and double-click **Start PhoneDeck.bat**.
2. The first run sets up its own Python packages, which takes about a minute. Then the window shows a QR code.
3. When the Firewall asks, tick **Private networks** and click **Allow**.

Scan the QR code with your phone, as in [Get started](#get-started). Keep the window open while you use it.
Run from the code, PhoneDeck uses the same‑Wi‑Fi link unless [cloudflared](https://github.com/cloudflare/cloudflared) is installed.

## Build the apps

| | How | Output |
|---|---|---|
| Mac | `./mac/build_app.sh` (needs Xcode command line tools) | `PhoneDeck.dmg` |
| Windows | double-click `windows\Build PhoneDeck.exe.bat` (needs Python) | `PhoneDeck.exe` |
| Both | push a tag like `v1.0.1`: GitHub Actions builds both and publishes a release | Releases page |

```
PhoneDeck/
├── mac/          Mac server, menu-bar app (Swift), build script, Mac buttons
├── windows/      Windows server, Win32 layer, exe build, Windows buttons
└── web/          The phone page (shared) and the Windows app icons
```

## Notes

- Mac builds are for Apple Silicon Macs.
- On Windows, apps running as administrator ignore the buttons unless PhoneDeck also runs as administrator.
- App names and logos belong to their owners. Windows app icons come from
  [dashboard-icons](https://github.com/homarr-labs/dashboard-icons), Wikimedia Commons and the Microsoft Store;
  on the Mac, PhoneDeck shows each app's own icon.
