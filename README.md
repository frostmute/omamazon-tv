# Omamazon TV

Virtual remote control for Amazon Fire TV Stick (and compatible Fire TV Cube / Fire TV Edition streaming devices), built as an Omarchy status bar plugin.

## Capabilities (1:1 Amazon Fire TV Remote Parity)

- **LAN Auto-Discovery & Multi-Device Switching**: Discovers Fire TV devices over mDNS (`avahi-browse`) and SSDP/DIAL (`dd.xml`), plus manual IP/hostname entry.
- **Native PIN Pairing (No ADB Required)**: Uses the Amazon Fire TV local REST protocol (DIAL port `8009` wake + HTTPS port `8080` with 4-digit PIN verification). Optional `adb` CLI fallback is also supported if installed.
- **Full Navigation & Playback**:
  - D-Pad ring (Up / Down / Left / Right / OK)
  - Back, Home, Menu
  - Previous, Rewind, Play/Pause, Fast Forward, Next
  - Power/Sleep, Wake (DIAL), TV Volume Up/Down/Mute, Live TV Guide
- **Alexa Voice Push-to-Talk**: Streams live 16 kHz mono PCM from PipeWire (`pw-record` / `parecord` / `arecord`) over `wss://<device>:9090/` to Alexa on the Fire TV.
- **Fast Text Entry**: Type searches, emails, and passwords directly from your Linux keyboard to the TV text field.
- **Installed Apps & Customizable Shortcuts**: Browse/search installed apps on the Fire TV, launch any package, and customize Pro buttons `1` and `2` plus the 4 quick app shortcuts.
- **Find My Remote & Bluetooth Shortcut**: Trigger the audible chime on a Fire TV Alexa Voice Remote Pro (`ringRemotes`) or jump to Fire TV Settings/Bluetooth.
- **Keyboard-Driven Panel**: When open, drive the TV directly with Arrow keys, `Enter`, `Backspace`, `H` (Home), `M` (Menu), `Space` (Play/Pause), `G` (Guide), `+`/`-`/`0` (Volume/Mute), `[` / `]` (Rewind/FF), `P` (Sleep), `R` (Ring), and `/` (Text Input).

## Install in Omarchy

```bash
omarchy plugin add https://github.com/frostmute/omamazon-tv.git --enable --yes
```

Or validate locally:

```bash
omarchy plugin validate ~/Projects/omamazon-tv
python3 -m unittest discover -s ~/Projects/omamazon-tv/tests -v
```

## IPC Shortcuts

Bind any action in Hyprland via `omarchy-shell`:

```bash
omarchy-shell frostmute.omamazon-tv toggle
omarchy-shell frostmute.omamazon-tv playPause
omarchy-shell frostmute.omamazon-tv home
omarchy-shell frostmute.omamazon-tv back
omarchy-shell frostmute.omamazon-tv volumeUp
omarchy-shell frostmute.omamazon-tv volumeDown
omarchy-shell frostmute.omamazon-tv mute
omarchy-shell frostmute.omamazon-tv power
omarchy-shell frostmute.omamazon-tv ring
```
