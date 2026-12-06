# Omamazon TV

Virtual remote control for Amazon Fire TV Stick (and compatible Fire TV Cube / Fire TV Edition streaming devices), built as an Omarchy status bar plugin.

## Capabilities

- **LAN Auto-Discovery & Multi-Device Switching**: Discovers Fire TV devices over mDNS (`avahi-browse`) and SSDP/DIAL (`dd.xml`), plus manual IP/hostname entry.
- **Native PIN Pairing (No ADB Required)**: Uses the Amazon Fire TV local REST protocol (DIAL port `8009` wake + HTTPS port `8080` with 4-digit PIN verification). Optional `adb` CLI fallback is also supported if installed.
- **Full Navigation & Playback**:
  - D-Pad ring (Up / Down / Left / Right / OK)
  - Back, Home, Menu
  - Previous, Rewind, Play/Pause, Fast Forward, Next
  - Power/Sleep, Wake (DIAL), TV Volume Up/Down/Mute, Live TV Guide
- **Alexa Voice Push-to-Talk**: Streams live 16 kHz mono PCM from PipeWire (`pw-record` / `parecord` / `arecord`) over `wss://<device>:9090/` to Alexa on the Fire TV.
- **Fast Text Entry**: Type searches and other text from your Linux keyboard to the TV text field (maximum 1,024 characters). Failed sends leave the text in the field.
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

## Connection, privacy, and ADB

Discovery is unauthenticated. A paired device keeps its saved endpoint when discovery reports the same identity elsewhere; remove and re-add it, then pair again, after an address change. Manually set API and DIAL ports are retained. REST and voice require separately trusted SHA-256 certificate fingerprints. Identity changes block the connection, and REST redirects are rejected. This depends on comparing fingerprints with an independently authenticated source; a fingerprint observed over the network alone does not prove device identity. Existing paired devices must configure trust before using REST or voice. Do not trust a fingerprint if you cannot verify it independently.

Key, text, and app-launch commands try ADB only when REST is unpaired, the connection fails before the request is sent, or the endpoint reports unsupported. They do not fall back after identity or authentication failures, or when the outcome is uncertain. Install `adb`, enable ADB debugging on the Fire TV, and authorize this computer on the TV first. ADB supports only mapped keys; its text fallback accepts printable ASCII except `%`, and may differ from REST input. Unsupported text fails instead of being sent. Voice, app listing and other REST features require pairing.

For CLI pairing and text, supply a JSON string on standard input: `printf '"1234"\n' | bin/omamazon-tv pair-verify --stdin` or `printf '"hello"\n' | bin/omamazon-tv text --stdin`. Avoid putting secrets in shell commands or shell history; use a private input source instead.

## Device certificate trust

In the installed plugin, select the device, open **Devices → Trust setup**, and use the executable path shown there in a terminal. Quote that path if it contains spaces. For a local checkout, the executable is `bin/omamazon-tv`. Run the executable with `fingerprint` to inspect the presented certificate. Obtain its SHA-256 certificate fingerprint from an independent, authenticated source and compare the values. Only if they match, configure it with the executable with `trust-device --sha256 <fingerprint>`. Repeat with `--voice` on both commands for the voice endpoint. Fingerprints may differ between endpoints. The application never automatically trusts the observed value. New devices and existing paired devices retain their pairing state but cannot use REST until REST trust is configured; voice requires both fingerprints. After configuring trust, reopen the panel or refresh device status; an existing paired device does not need to be paired again unless its identity is replaced. To replace a previously trusted identity, remove the device and add and pair it again.

The project does not currently know whether Fire TV exposes an independently verifiable certificate fingerprint or whether certificates are stable across updates. If you cannot verify it, do not enable this trust: use independently authorized ADB where applicable. Real-device protocol compatibility and certificate lifecycle have not been verified.

After a response is lost, the app reports an uncertain outcome and does not retry or switch to ADB; check the TV before retrying. ADB fallback is attempted only for an unpaired device, connection failure before an HTTP request is sent, or a REST endpoint that reports unsupported.
