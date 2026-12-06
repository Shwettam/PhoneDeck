# PhoneDeck

**Put your old or spare phone to work as a wireless Stream Deck for your Mac or Windows PC.**

PhoneDeck shows a grid of big buttons on your phone. The buttons change by themselves to match the app you're using
on your computer: Chrome buttons while you browse, Premiere Pro buttons while you edit, Netflix controls while you watch.
Any phone works, Android or iPhone, with nothing to install on it: the deck is a web page in the phone's browser.

## Download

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
2. Make sure the phone and the computer are on the **same Wi‑Fi**.
3. Scan the QR code with the phone's camera. The deck opens in the phone's browser. Tap once to go full screen.
4. Allow the one-time permission so the buttons can press keys:
   - **Mac:** System Settings → Privacy & Security → **Accessibility** → switch on **PhoneDeck**.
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

## Security

- A **6-digit PIN** is needed to connect (it's built into the QR code).
- The phone can only press the buttons in your `config.json`. There's no way to run commands, and terminals,
  script editors and automation tools are never offered.
- See and disconnect phones from the Mac's menu bar or `http://localhost:8765/admin` on the computer.
  Disconnecting changes the PIN.
- After 5 wrong PINs, that address is locked out for 60 seconds.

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

## Build it yourself

| | How | Output |
|---|---|---|
| Mac | `./mac/build_app.sh` (needs Xcode command line tools) | `PhoneDeck.dmg` |
| Windows | double-click `windows\Build PhoneDeck.exe.bat` (needs Python) | `PhoneDeck.exe` |
| Both | push a tag like `v1.0.1`: GitHub Actions builds both and publishes a release | Releases page |

To run straight from the code instead: `mac/Start PhoneDeck.command` or `windows\Start PhoneDeck.bat`.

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
