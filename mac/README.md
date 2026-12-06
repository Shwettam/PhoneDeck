# PhoneDeck: your old or spare phone as a Stream Deck for your Mac

The buttons change automatically to match the app you're using on your Mac.

## Install (once)
1. Download **PhoneDeck.dmg** from the [PhoneDeck website](https://shwettam.github.io/PhoneDeck-Website/) (or the [Releases page](https://github.com/Shwettam/PhoneDeck/releases)), open it and drag **PhoneDeck** onto **Applications**.
2. Open PhoneDeck from Applications or Launchpad. A grid icon appears in the **menu bar** (top right).
   Nothing else to install: PhoneDeck carries its own Python.
   If macOS says it "can't be opened" or "can't be checked", go to **System Settings → Privacy & Security** and click **Open Anyway**.

## Use it
Click the grid icon in the menu bar:
- **Switch**: turn PhoneDeck on or off.
- **QR code**: scan it with the phone's camera. Click the link under it to copy it.
- **Edit buttons (config.json)…**: shows your buttons file in Finder.
- **Quit PhoneDeck**: stops it completely.

**Browser media buttons**: while a browser (Safari, Chrome, Brave) is playing sound, its panel gets a "Playing in …" row with Previous, Play/Pause, Next and Mute. The row stays for 5 minutes after the sound stops, so you can resume.

Phone and Mac must be on the **same Wi‑Fi**. If you change Wi‑Fi, switch PhoneDeck off and on to get a fresh QR code.

(The old way still works too: double-click **Start PhoneDeck.command** and keep the Terminal window open.)

## One-time Mac permission
The first time you tap a shortcut button, macOS will block it. Go to
**System Settings → Privacy & Security → Accessibility** and switch on **PhoneDeck**
(or **Terminal**, if you started it with Start PhoneDeck.command). Then switch PhoneDeck off and on.

If buttons that control apps (like Volume) ask about "Automation", click **Allow**.

**Netflix panel**: while a Netflix video plays in Safari, Chrome or Brave, the phone shows Netflix controls:
Play/Pause, Back/Forward 10s, Skip Intro, Episodes, Next Episode, Full Screen, Mute and Volume.
- The first time, macOS asks whether PhoneDeck may control the browser. Click **Allow** (it reads the tab's address).
- **Episodes and Next Episode** also need the browser's **Allow JavaScript from Apple Events** switched on once.
  In Chrome or Brave: **View → Developer → Allow JavaScript from Apple Events**. In Safari: Settings → Advanced →
  **Show features for web developers**, then **Develop → Allow JavaScript from Apple Events**.
- Other sites can get their own panel too: add them under `"sites"` in config.json, keyed by part of the page address.

## Security
- Connected phones are listed with their model (sent by the phone; otherwise guessed from the browser), IP and connection time.
  - Mac: shown in the menu-bar menu, each with **Disconnect**.
  - Anywhere: http://localhost:8765/admin, on the computer itself.
- **Disconnect** removes that phone and changes the PIN, so it can't reconnect by itself. Reconnect your own phone by scanning the new QR code. A new link with the new PIN is shown on the computer.
- After 5 wrong PINs, that address is blocked for 60 seconds.

## Make the phone a dedicated deck
On an **Android** phone:
1. **Settings → Display → Screen timeout**: set it to the longest option. Or turn on
   **Developer options → Stay awake** (the screen stays on while charging).
2. In Chrome, open the PhoneDeck page, then use **⋮ → Add to Home screen**.
3. Turn on **App pinning**. It's under Settings → Security, and the name varies by phone. Open PhoneDeck and pin it.
   The phone is now locked to PhoneDeck until you unpin it.
4. Put it on a stand and keep it plugged in.

On an **iPhone**: Settings → Display & Brightness → **Auto-Lock → Never**; in Safari, **Share → Add to Home Screen**;
then lock it to PhoneDeck with **Guided Access** (Settings → Accessibility → Guided Access, triple-click the side button).

## Changing buttons
All buttons live in **config.json** (menu bar → **Edit buttons (config.json)…**). You don't need to touch any other file.
Changes show on the phone within a second after you save. No restart needed.

**Which app is which?** When you switch apps, the Terminal window prints a line like
`→ Now in front: Notes [com.apple.Notes] (no panel yet, showing default)`.
The part in brackets is the name to use in config.json.

### Button cheat sheet
```json
{ "label": "Save", "icon": "save", "color": "#1f3a5f", "action": { ... } }
```
| Action | Example |
|---|---|
| Keyboard shortcut | `{ "type": "keys", "keys": "cmd+shift+4" }` |
| Several shortcuts in a row | `{ "type": "keys", "keys": ["cmd+a", "cmd+c"] }` |
| Type text | `{ "type": "text", "text": "Hello!" }` |
| Open an app | `{ "type": "open", "app": "Notes" }` |
| Open a website | `{ "type": "url", "url": "https://youtube.com" }` |
| Volume | `{ "type": "volume", "direction": "up" }` (up / down / mute) |
| AppleScript | `{ "type": "applescript", "script": "tell application \"Music\" to playpause" }` |
| Show a Mac app's real icon on any button | add `"app": "Mission Control"` to the button |
| Slider (a full row) | `{ "slider": "volume", "label": "Volume", "icon": "volume" }`. Controls: `volume`, `brightness`, `music` |
| Section heading (a full row) | `{ "header": "Creative" }` |
| List recently used apps on a page | add `"recentApps": true` to the page |
| AirDrop the items selected in Finder | `{ "type": "airdrop" }` |
| Quit an app (like ⌘Q) | `{ "type": "quit" }` (the app in front) or `{ "type": "quit", "app": "Notes" }` |
| Go to another page | `{ "type": "page", "to": "apps" }` |
| Back to the app's panel | `{ "type": "back" }` |
| Pause | `{ "type": "wait", "ms": 300 }` |
| Do several things | put actions in a list: `[ {...}, {...} ]` |

Keys: `cmd`, `shift`, `opt`, `ctrl` + a letter/number or `return`, `tab`, `space`, `delete`,
`escape`, `up`/`down`/`left`/`right`, `f1`–`f12`, `plus`, `minus`, `slash`, `backtick`, `period`.

## Safety
The phone can only press buttons that are in your config.json, and it needs the 6-digit PIN
(saved in the hidden `.pin` file). Delete `.pin` to make a new PIN.

### Icons and themes
`"icon"` is the name of a built-in line icon, which every theme restyles:
search, window, camera, clapper, copy, paste, undo, redo, smile, volume, volume-x, settings, apps, lock, sun,
play, plus, minus, x, reopen, refresh, arrow-left, arrow-right, link, tabs, chevrons-left, chevrons-right,
eye, eye-off, zoom-in, download, upload, history, folder-plus, info, monitor, compass, airdrop, trash,
skip-back, skip-forward, play-pause, music, save, scissors, trim-in, trim-out, package, square, type, pen,
film, backspace, marker, cursor, blade, palette, command, file, sidebar, comment, sparkles, paw.
Buttons with `"app"` or an `open` action show the Mac app's real icon instead, tinted to match the theme.

To change the theme, tap the palette button at the top right of the phone screen and pick Dark (default), Light, Black & white or Coder.
The choice is saved on the phone.
