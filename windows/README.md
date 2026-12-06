# PhoneDeck for Windows: your old or spare phone as a Stream Deck for your PC

The buttons change automatically to match the app you're using on your PC.

## The easy way: PhoneDeck.exe
1. Download **PhoneDeck.exe** from the [PhoneDeck website](https://shwettam.github.io/PhoneDeck-Website/) (or the [Releases page](https://github.com/Shwettam/PhoneDeck/releases)).
   (Or build it yourself: double-click **Build PhoneDeck.exe.bat**. It needs Python and internet once and puts
   **PhoneDeck.exe** in the outer PhoneDeck folder. The finished exe doesn't need Python.)
2. Put **PhoneDeck.exe** anywhere, for example on the Desktop, and double-click it. If Windows says "Windows protected
   your PC", click **More info → Run anyway**. A window shows the QR code.
   **To stop PhoneDeck, close that window.**
3. Your buttons file and PIN live in **%APPDATA%\PhoneDeck**. The window prints the exact path.

## Start it (every time)
1. Double-click **Start PhoneDeck.bat**.
   - If Windows says "Windows protected your PC", click **More info → Run anyway**.
   - If Python isn't installed, the file opens the Python download page. Install it, and tick
     **"Add python.exe to PATH"** on the first screen of the installer. Then double-click the file again.
   - The first run takes about a minute to set up.
2. The first time, Windows Firewall asks about Python. Tick **Private networks** and click **Allow**.
   Without this, the phone can't connect.
3. The window shows a **QR code**. Scan it with the phone's camera, or type the address into the phone's browser.
4. Tap the screen once to go full screen.

Phone and PC must be on the **same Wi‑Fi**. Keep the PhoneDeck window open while you use it.

## Things to know
- **Apps running as administrator** (Task Manager, some installers and games) ignore the buttons.
  Windows blocks key presses from normal programs into admin windows. If you need that, right-click
  **Start PhoneDeck.bat** and choose **Run as administrator**.
- **Brightness** works on laptop screens. On a desktop monitor the brightness slider is hidden automatically.
- **Volume** and **Mute** show the normal Windows volume pop-up.
- **Terminals** (Command Prompt, PowerShell, Windows Terminal) only appear on the Recent page, never on the Apps page.
  PowerShell ISE, Power Automate, Task Scheduler and Registry Editor are never offered.

## Security
- Connected phones are listed with their model (sent by the phone; otherwise guessed from the browser), IP and connection time.
  - Mac: shown in the menu-bar menu, each with **Disconnect**.
  - Anywhere: http://localhost:8765/admin, on the computer itself.
- **Disconnect** removes that phone and changes the PIN, so it can't reconnect by itself. Reconnect your own phone by scanning the new QR code. A new link with the new PIN is shown on the computer.
- After 5 wrong PINs, that address is blocked for 60 seconds.

## Make the phone a dedicated deck
On an **Android** phone:
1. Turn on **Developer options → Stay awake** (the screen stays on while charging).
2. In Chrome, open the PhoneDeck page, then use **⋮ → Add to Home screen**.
3. Turn on **App pinning** (Settings → Security; the name varies by phone). Open PhoneDeck and pin it.
4. Put it on a stand and keep it plugged in.

On an **iPhone**: Settings → Display & Brightness → **Auto-Lock → Never**; in Safari, **Share → Add to Home Screen**;
then lock it to PhoneDeck with **Guided Access** (Settings → Accessibility → Guided Access, triple-click the side button).

## What's on the phone
- **Main panel (Windows)**: Search, Copilot, Task View, Screenshot (Snipping Tool), Record Screen, Copy, Paste, Undo,
  Emoji, Clipboard history, Mute, Play/Pause, Show Desktop, File Explorer, Settings, Quick Settings, Notifications,
  Apps, Recent, Lock PC, and Volume/Brightness sliders.
- **Apps**: everything in your Start menu, with sections for apps pinned to your taskbar and creative apps.
- **Recent**: apps that are open now and apps you recently closed. Tap one to switch to it or reopen it.
- **App panels** appear automatically when you use: File Explorer, Edge, Chrome, Brave, Firefox, VS Code, Notepad,
  Word, Excel, PowerPoint, Outlook, Spotify, VLC, Photos, Media Player, Calculator, Premiere Pro, After Effects,
  Photoshop, DaVinci Resolve, WhatsApp, Discord and Teams. Each has a **Back** tile (and **‹ Back** at the top)
  to get to the main panel. While on the main panel, the top bar shows **"<app> ›"** to go back to it.
- **Browser media buttons**: while a browser (Chrome, Brave, Edge, Firefox) is playing sound, its panel gets a "Playing in …" row with Previous, Play/Pause, Next and Mute. The row stays for 5 minutes after the sound stops, so you can resume.
- **Netflix panel**: when the browser window's title contains "Netflix", the phone shows Play/Pause, Back/Forward 10s,
  Skip Intro, Full Screen, Mute and Volume. (Subtitles and episode lists aren't possible on Windows without a browser extension.)
- **Themes**: tap the palette button at the top right: Dark (default), Light, Black & white or Coder.

## Changing buttons
All buttons live in **config.json**. Changes show on the phone within a second after you save.

**Which app is which?** When you switch apps, the PhoneDeck window prints a line like
`→ Now in front: Google Chrome  [chrome.exe]`.
The part in brackets is the name to use under `"apps"` in config.json.

### Button cheat sheet
```json
{ "label": "Save", "icon": "save", "color": "#1f3a5f", "action": { ... } }
```
| Action | Example |
|---|---|
| Keyboard shortcut | `{ "type": "keys", "keys": "ctrl+shift+s" }` (modifiers: `ctrl`, `shift`, `alt`, `win`) |
| Several shortcuts in a row | `{ "type": "keys", "keys": ["ctrl+a", "ctrl+c"] }` |
| Type text | `{ "type": "text", "text": "Hello" }` |
| Open or switch to an app | `{ "type": "open", "app": "Notepad" }` (the name as shown in the Start menu) |
| Open a web page or Windows link | `{ "type": "url", "url": "ms-settings:display" }` |
| Volume keys | `{ "type": "volume", "direction": "up" }` (`up`, `down`, `mute`) |
| Media keys | `{ "type": "media", "key": "playpause" }` (`playpause`, `next`, `previous`, `stop`) |
| Lock the PC | `{ "type": "lock" }` |
| Close an app (like clicking its X) | `{ "type": "quit" }` (the app in front) |
| Go to another page | `{ "type": "page", "to": "apps" }` |
| Go back | `{ "type": "back" }` |
| Slider (a full row) | `{ "slider": "volume", "label": "Volume", "icon": "volume" }`. Controls: `volume`, `brightness` |
| Section heading (a full row) | `{ "header": "Creative" }` |

Keys: letters, digits, `enter`, `tab`, `space`, `backspace`, `delete`, `escape`, `insert`, arrows, `home`/`end`,
`pageup`/`pagedown`, `f1`–`f24`, `printscreen`, `plus`, `minus`, `equals`, `comma`, `period`, `slash`,
`backslash`, `backtick`, `semicolon`, `quote`, `[`, `]`.

Icons: search, window, camera, copy, paste, undo, redo, smile, volume, volume-x, settings, apps, lock, sun, play,
play-pause, skip-back, skip-forward, plus, minus, x, refresh, reopen, arrow-left, arrow-right, link, folder,
folder-plus, file, save, trash, mail, send, calendar, bell, monitor, record, scissors, pen, and more (see `ICONS`
in ../web/index.html).
