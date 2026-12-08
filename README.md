# Omamazon TV

![Omamazon TV](preview.png)

Virtual remote control for Amazon Fire TV Stick (and compatible Fire TV Cube / Fire TV Edition streaming devices), built as a bar widget plugin for [Omarchy](https://omarchy.org/).

## Features

- **LAN Auto-Discovery & Multi-Device Management**: Discovers Amazon Fire TV devices over mDNS (`avahi-browse`) and SSDP/DIAL (`239.255.255.250:1900` + `dd.xml`), or add any device manually by IPv4/IPv6 address or hostname. Switch, pair, unpair, wake, or remove multiple devices from the **Devices** tab.
- **Native Local REST Pairing & Control**: Uses the Amazon Fire TV local REST protocol (DIAL wake on HTTP port `8009` + REST control on HTTPS port `8080`) with PIN verification (`4–8` alphanumeric characters, typically 4 digits on screen). Optional `adb` CLI fallback (port `5555`) is used if `adb` is installed and ADB debugging is enabled on the TV.
- **Full Remote Controls**:
  - **Navigation**: D-Pad (`Up`, `Down`, `Left`, `Right`, `OK`), `Back`, `Home`, `Menu`
  - **Media Transport**: `Previous`, `Rewind`, `Play / Pause`, `Fast Forward`, `Next`
  - **TV & System**: `Sleep` (Power), `Vol -`, `Mute`, `Vol +`, `Guide` (Live TV), `Settings` (opens Fire TV Settings for Bluetooth audio, display, and remotes), `Wake` (DIAL), and `Find Remote` (`ringRemotes` chime on compatible Alexa Voice Remote Pro hardware)
- **Alexa Voice Push-to-Talk**: Captures live 16 kHz mono 16-bit PCM microphone audio (`pw-record`, `parecord`, or `arecord`) and streams it over TLS WebSocket (`wss://<device>:9090/`) to Alexa on the Fire TV (up to 30 seconds per utterance).
- **Direct Keyboard Text Input**: Type searches and other text from your Linux keyboard to the TV text field (maximum 1,024 characters), with a dedicated TV `Backspace` button. Failed sends leave the text in the field.
- **Installed Apps & Customizable Shortcuts**: Fetches installed apps from your paired Fire TV (merged with a curated list of common streaming apps when offline or unavailable), launches any package ID, and lets you customize both **Pro 1 / Pro 2** buttons and all **4 Quick App Shortcuts** directly from the **Apps** tab (or right-click any Pro/Quick button on the Remote tab to jump straight to customizing it).
- **Keyboard-Driven Panel & Localization**: Drive the panel directly from the keyboard when open, with live Omarchy theme colors, RTL layout support, and `i18n/` translation catalog support (`Commons.Translations`).

## Requirements

- **Required**: `python3` (uses only the Python standard library; no pip packages needed)
- **Optional**:
  - `avahi-browse` (`avahi`) for mDNS LAN discovery (SSDP/DIAL discovery and manual IP entry work without it)
  - `pw-record` (`pipewire`), `parecord` (`pulseaudio-utils`), or `arecord` (`alsa-utils`) for Alexa Voice push-to-talk
  - `adb` (`android-tools`) for optional ADB fallback when Fire TV ADB debugging is enabled

## Installation

Install and enable directly from GitHub in Omarchy:

```bash
omarchy plugin add https://github.com/frostmute/omamazon-tv.git --enable --yes
```

Or install without immediately enabling (defaults to the `right` bar section when enabled):

```bash
omarchy plugin add https://github.com/frostmute/omamazon-tv.git
omarchy plugin enable frostmute.omamazon-tv
```

## Usage

### Bar Icon Mouse Actions

- **Left-Click**: Toggle the Omamazon TV remote panel
- **Middle-Click**: Send `Play / Pause` to the active Fire TV
- **Right-Click**: Wake the active device (if configured) and scan the LAN for Fire TV devices

### Initial Pairing & Certificate Confirmation

1. Click the bar icon to open the panel and switch to the **Devices** tab.
2. Click **Scan LAN** (or enter your Fire TV's IP address / hostname and click **Add**).
3. Click **Pair** — an inline banner displays the Fire TV's REST and Voice SHA-256 certificate fingerprints for confirmation.
4. Click **Trust & Show PIN** to pin the certificate fingerprints and display the 4-digit PIN on your TV screen. *(If a device was paired previously without saved trust, click **Trust** in the header or **Devices** tab and click **Confirm & Trust**.)*
5. Enter the PIN in the banner and click **Verify PIN** (or press `Enter`).

### Keyboard Shortcuts (Panel Open)

| Key | Action |
|---|---|
| `Tab` / `Shift+Tab` | Cycle tabs (`Remote` → `Apps` → `Devices`) |
| `Escape` | Unfocus active text box, or close panel |
| `Arrow Keys` | D-Pad Up / Down / Left / Right |
| `Enter` / `Return` | Select / OK |
| `Backspace` | Back |
| `Space` | Play / Pause |
| `H` | Home |
| `M` | Menu |
| `G` | Live TV Guide |
| `+` / `=` and `-` | Volume Up / Volume Down |
| `0` | Mute |
| `[` and `]` | Rewind / Fast Forward |
| `P` | Sleep / Power |
| `R` | Find Remote (`ringRemotes`) |
| `/` | Focus the TV text input box |

### Customizing Shortcuts

- Right-click **Pro 1**, **Pro 2**, or any of the **4 Quick App Shortcuts** on the **Remote** tab (or open the **Apps** tab and pick a target slot `Pro 1`, `Pro 2`, `Quick 1`–`Quick 4`), then click the slot button on any app row to assign it.
- To bind a Pro button (`btn1` or `btn2`) to a remote action instead of an app, use the CLI backend:

```bash
~/.config/omarchy/plugins/frostmute.omamazon-tv/bin/omamazon-tv set-binding \
  --slot btn2 --label Settings --kind action --value settings
```

## IPC Shortcuts

Bind any action in Hyprland via `omarchy-shell` targeting `frostmute.omamazon-tv`:

```bash
omarchy-shell frostmute.omamazon-tv open
omarchy-shell frostmute.omamazon-tv close
omarchy-shell frostmute.omamazon-tv show
omarchy-shell frostmute.omamazon-tv hide
omarchy-shell frostmute.omamazon-tv toggle
omarchy-shell frostmute.omamazon-tv discover
omarchy-shell frostmute.omamazon-tv wake
omarchy-shell frostmute.omamazon-tv playPause
omarchy-shell frostmute.omamazon-tv home
omarchy-shell frostmute.omamazon-tv back
omarchy-shell frostmute.omamazon-tv select
omarchy-shell frostmute.omamazon-tv menu
omarchy-shell frostmute.omamazon-tv guide
omarchy-shell frostmute.omamazon-tv volumeUp
omarchy-shell frostmute.omamazon-tv volumeDown
omarchy-shell frostmute.omamazon-tv mute
omarchy-shell frostmute.omamazon-tv power
omarchy-shell frostmute.omamazon-tv ring
omarchy-shell frostmute.omamazon-tv launchApp com.netflix.ninja
omarchy-shell frostmute.omamazon-tv sendText "the expanse"
```

## CLI Backend

The standalone backend at `bin/omamazon-tv` outputs JSON lines and supports:
`status`, `discover`, `fingerprint`, `trust-device`, `set-adb`, `add-device`, `select-device`, `remove-device`, `wake`, `pair-start`, `pair-verify`, `unpair`, `key`, `text`, `apps`, `launch`, `ring`, `device-info`, `set-binding`, and `voice-stream`.

For CLI pairing and text, supply a JSON string on standard input: `printf '"1234"\n' | bin/omamazon-tv pair-verify --stdin` or `printf '"hello"\n' | bin/omamazon-tv text --stdin`. Avoid putting secrets in shell commands or shell history; use a private input source instead.

## Connection, Privacy, and ADB

- Device state, pairing tokens, certificate fingerprints, and custom shortcut bindings are stored locally in `$XDG_STATE_HOME/omamazon-tv/config.json` (default `~/.local/state/omamazon-tv/config.json`) with `0700` directory and `0600` file permissions. Read-modify-write updates are serialized with an exclusive file lock and atomic fresh temporary file replacement, and failing to secure the credential directory raises an error.
- Discovery is unauthenticated. SSDP description fetches are restricted to the responding packet's source address and reject HTTP redirects. A paired device keeps its saved endpoint when discovery reports the same identity elsewhere; remove and re-add it, then pair again, after an address change. Manually set API and DIAL ports are retained. REST and voice require separately trusted SHA-256 certificate fingerprints. Identity changes block the connection, and REST redirects are rejected. Existing paired devices must configure trust before using REST or voice.
- ADB fallback is **off by default per device** and kept separate from REST certificate trust. To allow ADB fallback for a specific device, install `adb`, enable ADB debugging on the Fire TV, authorize this computer on the TV, and explicitly enable ADB per device in **Devices → Enable ADB** (or `bin/omamazon-tv set-adb --enable`). Before sending any command or text over ADB, the backend verifies the target is authorized (`device` state) and matches the device's pinned `ro.serialno` serial number. Key, text, and app-launch commands try ADB only when opted-in and REST is unpaired, the connection fails before the request is sent, or the endpoint reports unsupported—never after identity/authentication failures or when the outcome is uncertain. ADB supports only mapped keys; its text fallback accepts printable ASCII except `%`, and may differ from REST input. Unsupported text fails instead of being sent. Voice, app listing, and other REST features require pairing.
- After a response is lost, the app reports an uncertain outcome and does not retry or switch to ADB; check the TV before retrying.
- Network-derived device names, app labels, and status messages are bounded and sanitized before display, and all QML text elements render as `Text.PlainText`.

## Device Certificate Trust

Omamazon TV pins the Fire TV's local self-signed TLS certificate SHA-256 fingerprints (`tlsFingerprint` for REST on port `8080`, `voiceFingerprint` for voice on port `9090`) before sending any PIN, pairing token, command, or voice stream, and blocks connections immediately if the certificate ever changes (`identity_mismatch`).

- **In the UI**: Clicking **Pair** (on an untrusted device) or **Trust** (in the header or **Devices** tab) displays the presented SHA-256 fingerprints in an inline confirmation banner so you can review and pin them via **Trust & Show PIN** or **Confirm & Trust** without leaving the panel.
- **In the terminal**: Open **Devices → Trust setup** to copy the installed `bin/omamazon-tv` path, inspect with `fingerprint` (and `fingerprint --voice`), and pin with `trust-device --sha256 <fingerprint>` (and `--voice`).

To replace a previously trusted identity after a hardware swap or certificate rotation, remove the device and add and pair it again. If you do not wish to pin a network-observed certificate, use independently authorized ADB where applicable.

## Managing & Removing

```bash
# Disable or re-enable in the bar
omarchy plugin disable frostmute.omamazon-tv
omarchy plugin enable frostmute.omamazon-tv

# Update a git-installed plugin
omarchy plugin update frostmute.omamazon-tv

# Remove completely
omarchy plugin remove frostmute.omamazon-tv
```

## Development & Verification

```bash
omarchy plugin validate ~/Projects/omamazon-tv
python3 -m unittest discover -s ~/Projects/omamazon-tv/tests -v
```

## License

[MIT](LICENSE)
