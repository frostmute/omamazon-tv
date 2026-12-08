"""Core Amazon Fire TV & streaming device protocol backend for Omamazon TV.

Implements:
- LAN discovery via mDNS (avahi-browse) and SSDP/DIAL (dd.xml)
- Amazon Fire TV Local REST API ("Lightning", DIAL port 8009 + HTTPS port 8080)
- PIN pairing, token storage (0600), auto-wake on idle, navigation/media/power/volume
- Installed app listing & launching, keyboard text injection, Find My Remote
- Alexa voice streaming over pure-Python TLS WebSocket (wss://...:9090/)
- Optional ADB CLI fallback when `adb` is installed on the host
"""

from __future__ import annotations

import base64
from contextlib import contextmanager
import fcntl
import hashlib
import http.client
import ipaddress
import json
import os
import re
import secrets
import shlex
import select
import shutil
import signal
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

API_KEY = "0987654321"
DEFAULT_API_PORT = 8080
DEFAULT_DIAL_PORT = 8009
DEFAULT_VOICE_PORT = 9090
DEFAULT_ADB_PORT = 5555

DIAL_TIMEOUT = 2.0
COMMAND_TIMEOUT = 3.0
API_TIMEOUT = 6.0
WAKE_SETTLE_SECONDS = 0.25
MAX_RESPONSE_BYTES = 1024 * 1024
MAX_APPS = 250
MAX_DEVICES = 32
MAX_TEXT_LEN = 1024
VOICE_SAMPLE_RATE = 16000
VOICE_CHUNK_BYTES = 3200  # 100ms of 16kHz mono s16le
VOICE_MAX_SECONDS = 30

USER_AGENT = "okhttp/4.10.0"

FIRETV_MODEL_NAMES = {
    "AFTKM": "Fire TV Stick 4K Max (2nd Gen)",
    "AFTKA": "Fire TV Stick 4K Max (1st Gen)",
    "AFTKRT": "Fire TV Stick 4K (2nd Gen)",
    "AFTMM": "Fire TV Stick 4K (1st Gen)",
    "AFTSS": "Fire TV Stick (3rd Gen)",
    "AFTSSS": "Fire TV Stick Lite",
    "AFTT": "Fire TV Stick (2nd Gen)",
    "AFTM": "Fire TV Stick (1st Gen)",
    "AFTGAZL": "Fire TV Cube (3rd Gen)",
    "AFTR": "Fire TV Cube (2nd Gen)",
    "AFTA": "Fire TV Cube (1st Gen)",
    "AFTBAMR": "Fire TV Stick 4K Select",
    "AFTN": "Fire TV (3rd Gen Pendant)",
    "AFTS": "Fire TV (2nd Gen)",
    "AFTB": "Fire TV (1st Gen)",
}

DEFAULT_PRESET_APPS = [
    {"name": "Prime Video", "package": "com.amazon.firebat", "icon": "󰔂"},
    {"name": "Netflix", "package": "com.netflix.ninja", "icon": "󰐊"},
    {"name": "YouTube", "package": "com.amazon.firetv.youtube", "icon": "󰻏"},
    {"name": "Disney+", "package": "com.disney.disneyplus", "icon": "󰄙"},
]

DEFAULT_PRO_BUTTONS = [
    {"slot": "btn1", "label": "Plex", "kind": "app", "value": "com.plexapp.android"},
    {"slot": "btn2", "label": "Settings", "kind": "action", "value": "settings"},
]

CURATED_APPS = [
    {"name": "Prime Video", "package": "com.amazon.firebat"},
    {"name": "Netflix", "package": "com.netflix.ninja"},
    {"name": "YouTube", "package": "com.amazon.firetv.youtube"},
    {"name": "Disney+", "package": "com.disney.disneyplus"},
    {"name": "Hulu", "package": "com.hulu.plus"},
    {"name": "HBO Max", "package": "com.hbo.hbonow"},
    {"name": "Apple TV+", "package": "com.apple.atve.amazon.appletv"},
    {"name": "Plex", "package": "com.plexapp.android"},
    {"name": "Spotify", "package": "com.spotify.tv.android"},
    {"name": "Twitch", "package": "tv.twitch.android.viewer"},
    {"name": "Peacock TV", "package": "com.peacock.peacockfiretv"},
    {"name": "Paramount+", "package": "com.cbs.ott"},
    {"name": "Tubi", "package": "com.tubitv.ott"},
    {"name": "Kodi", "package": "org.xbmc.kodi"},
    {"name": "Amazon Music", "package": "com.amazon.bueller.music"},
    {"name": "Fire TV Settings", "package": "settings"},
]

KEY_ACTIONS = {
    "dpad_up": ("firetv", "dpad_up"),
    "dpad_down": ("firetv", "dpad_down"),
    "dpad_left": ("firetv", "dpad_left"),
    "dpad_right": ("firetv", "dpad_right"),
    "select": ("firetv", "select"),
    "home": ("firetv", "home"),
    "back": ("firetv", "back"),
    "menu": ("firetv", "menu"),
    "backspace": ("firetv", "backspace"),
    "volume_up": ("firetv", "volume_up"),
    "volume_down": ("firetv", "volume_down"),
    "mute": ("firetv", "mute"),
    "sleep": ("firetv", "sleep"),
    "power": ("firetv", "sleep"),
    "guide": ("firetv", "guide"),
    "play_pause": ("media", "play"),
    "play": ("media", "play"),
    "pause": ("media", "pause"),
    "rewind": ("media", "scan_back"),
    "fast_forward": ("media", "scan_forward"),
    "next": ("media", "MEDIA_NEXT"),
    "previous": ("media", "MEDIA_PREVIOUS"),
    "settings": ("special", "settings"),
    "ring_remotes": ("special", "ring_remotes"),
    "wake": ("special", "wake"),
}

ADB_KEYCODES = {
    "dpad_up": "19",
    "dpad_down": "20",
    "dpad_left": "21",
    "dpad_right": "22",
    "select": "23",
    "home": "3",
    "back": "4",
    "menu": "82",
    "backspace": "67",
    "volume_up": "24",
    "volume_down": "25",
    "mute": "164",
    "sleep": "223",
    "power": "26",
    "wake": "224",
    "guide": "172",
    "play_pause": "85",
    "play": "126",
    "pause": "127",
    "rewind": "89",
    "fast_forward": "90",
    "next": "87",
    "previous": "88",
}

_HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
_PKG_RE = re.compile(r"^[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*$")
_PIN_RE = re.compile(r"^[A-Za-z0-9]{4,8}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


class BackendError(Exception):
    """Structured error surfaced to CLI/QML."""

    def __init__(self, code: str, message: str, status: int | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def sanitize_text(value: Any, max_len: int = 160) -> str:
    """Strip control characters and bound string length for safe UI display."""
    if value is None:
        return ""
    cleaned = _CONTROL_RE.sub(" ", str(value)).strip()
    if len(cleaned) > max_len:
        return cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def validate_host(host: str) -> str:
    """Validate an IPv4/IPv6 address or DNS/mDNS hostname."""
    raw = str(host or "").strip()
    if not raw or len(raw) > 253 or any(c in raw for c in "/\\?#@ \t\r\n"):
        raise BackendError("invalid_host", "Host must be a valid IP address or hostname.")
    if raw.startswith("[") and raw.endswith("]"):
        raw = raw[1:-1]
    try:
        ipaddress.ip_address(raw)
        return raw
    except ValueError:
        pass
    if not _HOST_RE.match(raw):
        raise BackendError("invalid_host", f"Invalid hostname or IP: {sanitize_text(raw, 64)}")
    return raw


def url_host(host: str) -> str:
    """Format host for URL authority (bracketing IPv6 literals)."""
    try:
        ip = ipaddress.ip_address(host)
        if ip.version == 6:
            return f"[{host}]"
    except ValueError:
        pass
    return host


def validate_port(port: int | str, default: int) -> int:
    try:
        val = int(port)
    except (TypeError, ValueError):
        return default
    if not (1 <= val <= 65535):
        raise BackendError("invalid_port", f"Port out of range: {port}")
    return val


def validate_package(package: str) -> str:
    pkg = str(package or "").strip()
    if not pkg or len(pkg) > 128 or not _PKG_RE.match(pkg):
        raise BackendError("invalid_package", "Invalid application package identifier.")
    return pkg


def validate_pin(pin: str) -> str:
    cleaned = str(pin or "").strip()
    if not _PIN_RE.match(cleaned):
        raise BackendError("invalid_pin", "PIN must be 4–8 alphanumeric characters.")
    return cleaned


def friendly_model_label(model_code: str) -> str:
    code = sanitize_text(model_code, 48).upper()
    if code in FIRETV_MODEL_NAMES:
        return FIRETV_MODEL_NAMES[code]
    return sanitize_text(model_code, 48) or "Fire TV"


def classify_device_type(model_code: str, name: str = "") -> str:
    code = (model_code or "").upper()
    lower = (name or "").lower()
    if code in {"AFTGAZL", "AFTR", "AFTA"} or "cube" in lower:
        return "fire_tv_cube"
    if code.startswith("AFT") or "stick" in lower:
        return "fire_tv_stick"
    if "fire tv" in lower or "firetv" in lower or "amazon" in lower:
        return "fire_tv"
    return "streaming_device"


def default_state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return Path(base) / "omamazon-tv"


class ConfigStore:
    """Persists saved devices, tokens, active selection, and button mappings."""

    def __init__(self, state_dir: Path | None = None):
        self.state_dir = Path(state_dir) if state_dir else default_state_dir()
        self.config_path = self.state_dir / "config.json"
        self.lock_path = self.state_dir / ".config.lock"

    def _ensure_secure_state_dir(self) -> None:
        if self.state_dir.is_symlink():
            raise BackendError("state_dir_insecure", f"Credential directory must not be a symlink: {self.state_dir}")
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            os.chmod(self.state_dir, 0o700)
            st = os.lstat(self.state_dir)
        except OSError as exc:
            raise BackendError("state_dir_insecure", f"Could not secure credential directory {self.state_dir}: {exc}") from exc
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise BackendError("state_dir_insecure", f"Credential directory is not a regular directory: {self.state_dir}")
        if st.st_uid != os.geteuid() or (stat.S_IMODE(st.st_mode) & 0o077) != 0:
            raise BackendError("state_dir_insecure", f"Credential directory permissions are unsafe: {self.state_dir}")

    @contextmanager
    def locked(self, shared: bool = False):
        self._ensure_secure_state_dir()
        if self.lock_path.is_symlink():
            raise BackendError("state_dir_insecure", f"Lock file must not be a symlink: {self.lock_path}")
        try:
            fd = os.open(str(self.lock_path), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        except OSError as exc:
            raise BackendError("state_dir_insecure", f"Could not open credential lock file: {exc}") from exc
        try:
            os.chmod(self.lock_path, 0o600)
            fcntl.flock(fd, fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
            yield
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)

    def _default_data(self) -> dict[str, Any]:
        return {
            "version": 1,
            "activeDeviceId": "",
            "devices": [],
            "presets": [dict(p) for p in DEFAULT_PRESET_APPS],
            "proButtons": [dict(b) for b in DEFAULT_PRO_BUTTONS],
        }

    def _read_unlocked(self) -> dict[str, Any]:
        if not self.config_path.exists():
            return self._default_data()
        try:
            raw = self.config_path.read_text(encoding="utf-8")
            data = json.loads(raw)
            if not isinstance(data, dict):
                return self._default_data()
        except Exception:
            return self._default_data()

        out = self._default_data()
        out["activeDeviceId"] = str(data.get("activeDeviceId") or "")
        devices = data.get("devices")
        if isinstance(devices, list):
            out["devices"] = [d for d in devices[:MAX_DEVICES] if isinstance(d, dict) and d.get("host")]
        presets = data.get("presets")
        if isinstance(presets, list) and len(presets) == 4:
            out["presets"] = [p for p in presets if isinstance(p, dict)]
        pro = data.get("proButtons")
        if isinstance(pro, list) and len(pro) == 2:
            out["proButtons"] = [b for b in pro if isinstance(b, dict)]
        return out

    def load(self) -> dict[str, Any]:
        if not self.state_dir.exists() and not self.config_path.exists():
            return self._default_data()
        with self.locked(shared=True):
            return self._read_unlocked()

    def _write_unlocked(self, data: dict[str, Any]) -> None:
        self._ensure_secure_state_dir()
        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.state_dir,
                prefix=".config.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                tmp_path = handle.name
                os.chmod(tmp_path, 0o600)
                json.dump(data, handle, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, self.config_path)
            tmp_path = None
            os.chmod(self.config_path, 0o600)
        except OSError as exc:
            raise BackendError("state_save_failed", f"Could not securely write credential state: {exc}") from exc
        finally:
            if tmp_path is not None:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    def save(self, data: dict[str, Any]) -> None:
        with self.locked(shared=False):
            self._write_unlocked(data)

    def transaction(self, fn):
        with self.locked(shared=False):
            data = self._read_unlocked()
            result = fn(data)
            self._write_unlocked(data)
            return data, result

    @staticmethod
    def public_device(device: dict[str, Any]) -> dict[str, Any]:
        """Return device metadata safe for UI state without exposing raw token."""
        return {
            "id": sanitize_text(device.get("id"), 64),
            "name": sanitize_text(device.get("name") or device.get("host"), 80),
            "host": sanitize_text(device.get("host"), 253),
            "port": int(device.get("port") or DEFAULT_API_PORT),
            "dialPort": int(device.get("dialPort") or DEFAULT_DIAL_PORT),
            "adbPort": int(device.get("adbPort") or DEFAULT_ADB_PORT),
            "model": sanitize_text(device.get("model"), 48),
            "modelLabel": friendly_model_label(str(device.get("model") or "")),
            "deviceType": sanitize_text(device.get("deviceType") or "fire_tv_stick", 32),
            "udn": sanitize_text(device.get("udn"), 80),
            "paired": bool(device.get("clientToken")),
            "restTrusted": bool(device.get("tlsFingerprint")),
            "voiceTrusted": bool(device.get("voiceFingerprint")),
            "adbEnabled": bool(device.get("adbEnabled")) and bool(device.get("adbSerial")),
            "adbSerial": sanitize_text(device.get("adbSerial"), 64),
            "source": sanitize_text(device.get("source") or "manual", 24),
        }

    def get_active_device(self, data: dict[str, Any], device_id: str = "") -> dict[str, Any] | None:
        devices = data.get("devices") or []
        if not devices:
            return None
        target = device_id or data.get("activeDeviceId") or ""
        for dev in devices:
            if dev.get("id") == target or dev.get("host") == target:
                return dev
        return None if device_id else devices[0]

    def upsert_device(self, data: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
        host = validate_host(incoming["host"])
        devices = data.setdefault("devices", [])
        dev_id = sanitize_text(incoming.get("id") or f"ftv-{host}", 64)

        existing = None
        for dev in devices:
            if (incoming.get("udn") and dev.get("udn") == incoming.get("udn")) or dev.get("host") == host or dev.get("id") == dev_id:
                existing = dev
                break

        if existing is None:
            if len(devices) >= MAX_DEVICES:
                raise BackendError("limit_reached", f"Maximum of {MAX_DEVICES} devices reached.")
            existing = {
                "id": dev_id,
                "host": host,
                "port": validate_port(incoming.get("port"), DEFAULT_API_PORT),
                "dialPort": validate_port(incoming.get("dialPort"), DEFAULT_DIAL_PORT),
                "adbPort": validate_port(incoming.get("adbPort"), DEFAULT_ADB_PORT),
                "name": sanitize_text(incoming.get("name") or host, 80),
                "model": sanitize_text(incoming.get("model") or "", 48),
                "deviceType": sanitize_text(incoming.get("deviceType") or "fire_tv_stick", 32),
                "udn": sanitize_text(incoming.get("udn") or "", 80),
                "clientToken": str(incoming.get("clientToken") or ""),
                "source": sanitize_text(incoming.get("source") or "manual", 24),
            }
            devices.append(existing)
        else:
            # Discovery is unauthenticated: never redirect or reconfigure a paired endpoint.
            if existing.get("clientToken") and incoming.get("source") != "manual":
                return existing
            if existing.get("clientToken") and existing.get("host") != host:
                raise BackendError("re_pair_required", "Remove and re-add the device before changing its host.")
            existing["host"] = host
            if incoming.get("source") == "manual":
                existing["source"] = "manual"
            if incoming.get("name"):
                existing["name"] = sanitize_text(incoming["name"], 80)
            if incoming.get("model"):
                existing["model"] = sanitize_text(incoming["model"], 48)
            if incoming.get("deviceType"):
                existing["deviceType"] = sanitize_text(incoming["deviceType"], 32)
            if incoming.get("udn"):
                existing["udn"] = sanitize_text(incoming["udn"], 80)
            if incoming.get("port") and (existing.get("source") != "manual" or incoming.get("source") == "manual"):
                existing["port"] = validate_port(incoming["port"], DEFAULT_API_PORT)
            if incoming.get("dialPort") and (existing.get("source") != "manual" or incoming.get("source") == "manual"):
                existing["dialPort"] = validate_port(incoming["dialPort"], DEFAULT_DIAL_PORT)
            if incoming.get("adbPort"):
                existing["adbPort"] = validate_port(incoming["adbPort"], DEFAULT_ADB_PORT)
            if incoming.get("clientToken"):
                existing["clientToken"] = str(incoming["clientToken"])

        if not data.get("activeDeviceId"):
            data["activeDeviceId"] = existing["id"]
        return existing


def _unverified_ssl_context() -> ssl.SSLContext:
    """Create TLS context for local Fire TV self-signed HTTPS/WSS endpoints."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def normalize_fingerprint(value: str) -> str:
    fingerprint = str(value or "").replace(":", "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        raise BackendError("invalid_fingerprint", "Fingerprint must be a SHA-256 certificate fingerprint (64 hexadecimal characters).")
    return fingerprint


def verify_peer_fingerprint(sock, expected: str) -> None:
    expected = normalize_fingerprint(expected)
    certificate = sock.getpeercert(binary_form=True)
    actual = hashlib.sha256(certificate).hexdigest() if certificate else ""
    if not secrets.compare_digest(actual, expected):
        raise BackendError("identity_mismatch", "Device certificate changed; connection blocked. Verify the device and reconfigure trust.")


def observe_fingerprint(host: str, port: int) -> str:
    # This observation is not authenticated. Compare it with a trusted independent source.
    try:
        with socket.create_connection((validate_host(host), validate_port(port, DEFAULT_API_PORT)), timeout=API_TIMEOUT) as raw:
            with _unverified_ssl_context().wrap_socket(raw, server_hostname=host) as tls:
                return hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest()
    except (OSError, ssl.SSLError) as exc:
        raise BackendError("connect_failed", f"Could not inspect device certificate: {exc}") from exc


class FireTVRestClient:
    """Zero-dependency client for Amazon Fire TV local REST + DIAL protocols."""

    def __init__(
        self,
        host: str,
        port: int = DEFAULT_API_PORT,
        dial_port: int = DEFAULT_DIAL_PORT,
        client_token: str = "",
        api_key: str = API_KEY,
        fingerprint: str = "",
        voice_fingerprint: str = "",
    ):
        self.host = validate_host(host)
        self.port = validate_port(port, DEFAULT_API_PORT)
        self.dial_port = validate_port(dial_port, DEFAULT_DIAL_PORT)
        self.client_token = client_token
        self.api_key = api_key
        self.fingerprint = fingerprint
        self.voice_fingerprint = voice_fingerprint
        self._ssl_ctx = _unverified_ssl_context()

    @property
    def base_url(self) -> str:
        return f"https://{url_host(self.host)}:{self.port}"

    @property
    def dial_url(self) -> str:
        return f"http://{url_host(self.host)}:{self.dial_port}/apps/FireTVRemote"

    def _headers(self, include_token: bool = True, has_body: bool = False) -> dict[str, str]:
        headers = {
            "X-Api-Key": self.api_key,
            "User-Agent": USER_AGENT,
        }
        if has_body:
            headers["Content-Type"] = "application/json; charset=utf-8"
        if include_token and self.client_token:
            headers["X-Client-Token"] = self.client_token
        return headers

    def _request_json(
        self, method: str, path: str, payload: dict[str, Any] | None = None,
        timeout: float = API_TIMEOUT, include_token: bool = True,
    ) -> Any:
        # Connect and verify before sending any HTTP headers, PIN, or token.
        if not self.fingerprint:
            raise BackendError("identity_untrusted", "Verify and trust the device certificate fingerprint first; see README.")
        conn = http.client.HTTPSConnection(self.host, self.port, timeout=timeout, context=self._ssl_ctx)
        try:
            try:
                conn.connect()
            except (OSError, ssl.SSLError) as exc:
                raise BackendError("connect_failed", f"Could not connect to Fire TV: {exc}") from exc
            verify_peer_fingerprint(conn.sock, self.fingerprint)
            body = json.dumps(payload).encode("utf-8") if payload is not None else (b"" if method == "POST" else None)
            try:
                conn.request(method, path, body=body, headers=self._headers(include_token, payload is not None))
                resp = conn.getresponse()
                raw = resp.read(MAX_RESPONSE_BYTES + 1)
            except (OSError, http.client.HTTPException) as exc:
                raise BackendError("outcome_unknown", "Device response was lost; the operation may have completed. Check the TV before retrying.") from exc
            if len(raw) > MAX_RESPONSE_BYTES:
                raise BackendError("response_too_large", "Device response exceeded size limit; the operation may have completed.")
            if 300 <= resp.status < 400:
                raise BackendError("redirect_rejected", "Device returned a redirect; credentials were not forwarded.", status=resp.status)
            if resp.status in (401, 403):
                raise BackendError("auth_error", "Pairing token missing or rejected by Fire TV. Please pair again.", status=resp.status)
            if resp.status >= 400:
                raise BackendError("http_error", f"Fire TV HTTP {resp.status}: {sanitize_text(raw.decode('utf-8', errors='replace') or resp.reason, 120)}", status=resp.status)
            if not raw:
                return None
            response_text = raw.decode("utf-8", errors="replace").strip()
            if not response_text:
                return None
            try:
                return json.loads(response_text)
            except json.JSONDecodeError:
                return {"raw": sanitize_text(response_text, 256)}
        finally:
            conn.close()

    def dial_state(self) -> str:
        conn = http.client.HTTPConnection(self.host, self.dial_port, timeout=DIAL_TIMEOUT)
        try:
            conn.request("GET", "/apps/FireTVRemote", headers={"User-Agent": USER_AGENT})
            resp = conn.getresponse()
            if resp.status != 200:
                return "unknown"
            raw = resp.read(16384).decode("utf-8", errors="replace")
            root = ET.fromstring(raw)
            for elem in root.iter():
                if elem.tag.endswith("state") and elem.text:
                    return elem.text.strip().lower()
        except Exception:
            return "unknown"
        finally:
            conn.close()
        return "unknown"

    def wake_up(self) -> bool:
        conn = http.client.HTTPConnection(self.host, self.dial_port, timeout=DIAL_TIMEOUT)
        try:
            conn.request(
                "POST",
                "/apps/FireTVRemote",
                body=b"",
                headers={"Content-Type": "text/plain; charset=utf-8", "User-Agent": USER_AGENT},
            )
            resp = conn.getresponse()
            _ = resp.read(1024)
            if 300 <= resp.status < 400 or resp.status >= 400:
                return False
            time.sleep(WAKE_SETTLE_SECONDS)
            return True
        except Exception:
            return False
        finally:
            conn.close()

    def _with_wake_retry(self, fn):
        # A failed response may follow execution; never replay an operation automatically.
        return fn()

    def pair_start(self, friendly_name: str) -> Any:
        def _call():
            return self._request_json(
                "POST",
                "/v1/FireTV/pin/display",
                payload={"friendlyName": sanitize_text(friendly_name, 48) or "Omamazon TV"},
                timeout=API_TIMEOUT,
                include_token=False,
            )

        return self._with_wake_retry(_call)

    def pair_verify(self, pin: str) -> str:
        clean_pin = validate_pin(pin)
        res = self._request_json(
            "POST",
            "/v1/FireTV/pin/verify",
            payload={"pin": clean_pin},
            timeout=API_TIMEOUT,
            include_token=False,
        )
        token = ""
        if isinstance(res, dict):
            token = str(res.get("description") or res.get("clientToken") or res.get("token") or "")
        if not token:
            raise BackendError("pair_failed", "Fire TV did not return a pairing token. Check the PIN and try again.")
        self.client_token = token
        return token

    def status(self) -> dict[str, Any]:
        res = self._request_json("GET", "/v1/FireTV/status", timeout=COMMAND_TIMEOUT)
        return res if isinstance(res, dict) else {"status": res}

    def device_info(self) -> dict[str, Any]:
        info = self._with_wake_retry(lambda: self._request_json("GET", "/v1/FireTV", timeout=API_TIMEOUT))
        return info if isinstance(info, dict) else {"info": info}

    def keyboard_info(self) -> dict[str, Any]:
        info = self._with_wake_retry(lambda: self._request_json("GET", "/v1/FireTV/keyboard", timeout=COMMAND_TIMEOUT))
        return info if isinstance(info, dict) else {"keyboard": info}

    def send_action(self, action_name: str, mode: str = "press") -> Any:
        if action_name not in KEY_ACTIONS:
            raise BackendError("invalid_action", f"Unsupported remote action: {sanitize_text(action_name, 40)}")
        kind, mapped = KEY_ACTIONS[action_name]
        key_type = {"press": "keyDownUp", "down": "keyDown", "up": "keyUp"}.get(mode, "keyDownUp")

        if kind == "special":
            if mapped == "wake":
                woke = self.wake_up()
                if self.client_token:
                    try:
                        self._request_json(
                            "POST",
                            "/v1/FireTV?action=home",
                            payload={"keyActionType": "keyDownUp"},
                            timeout=COMMAND_TIMEOUT,
                        )
                    except BackendError:
                        pass
                return {"woken": woke}
            if mapped == "ring_remotes":
                return self._with_wake_retry(
                    lambda: self._request_json("POST", "/v1/FireTV/ringRemotes", timeout=API_TIMEOUT)
                )
            if mapped == "settings":
                return self._with_wake_retry(
                    lambda: self._request_json("POST", "/v1/FireTV/app/settings", timeout=COMMAND_TIMEOUT)
                )

        if kind == "media":
            if mapped == "scan_forward":
                return self._with_wake_retry(
                    lambda: self._request_json(
                        "POST",
                        "/v1/media?action=scan",
                        payload={"direction": "forward", "keyAction": {"keyActionType": key_type}},
                        timeout=COMMAND_TIMEOUT,
                    )
                )
            if mapped == "scan_back":
                return self._with_wake_retry(
                    lambda: self._request_json(
                        "POST",
                        "/v1/media?action=scan",
                        payload={"direction": "back", "keyAction": {"keyActionType": key_type}},
                        timeout=COMMAND_TIMEOUT,
                    )
                )
            return self._with_wake_retry(
                lambda: self._request_json(
                    "POST",
                    f"/v1/media?action={urllib.parse.quote(mapped)}",
                    timeout=COMMAND_TIMEOUT,
                )
            )

        try:
            return self._with_wake_retry(
                lambda: self._request_json(
                    "POST",
                    f"/v1/FireTV?action={urllib.parse.quote(mapped)}",
                    payload={"keyActionType": key_type},
                    timeout=COMMAND_TIMEOUT,
                )
            )
        except BackendError as exc:
            if action_name in ("volume_up", "volume_down", "mute") and exc.status == 500:
                raise BackendError(
                    "volume_unsupported",
                    "TV volume control is not enabled on this Fire TV (enable HDMI-CEC / Equipment Control in Fire TV Settings).",
                    status=500,
                ) from exc
            raise

    def send_text(self, text: str) -> Any:
        cleaned = str(text or "")
        if len(cleaned) > MAX_TEXT_LEN:
            raise BackendError("text_too_long", f"Text exceeds the {MAX_TEXT_LEN}-character limit.")
        if not cleaned:
            raise BackendError("empty_text", "Text cannot be empty.")

        def _post_text():
            try:
                return self._request_json("POST", "/v1/FireTV/text", payload={"text": cleaned}, timeout=API_TIMEOUT)
            except BackendError as exc:
                if exc.status in (404, 405, 501):
                    return self._request_json("POST", "/v1/FireTV/keyboard", payload={"text": cleaned}, timeout=API_TIMEOUT)
                raise

        return self._with_wake_retry(_post_text)

    def get_apps(self) -> list[dict[str, Any]]:
        raw = None
        for endpoint in ("/v1/FireTV/appsV2", "/v1/FireTV/apps"):
            try:
                raw = self._with_wake_retry(lambda ep=endpoint: self._request_json("GET", ep, timeout=API_TIMEOUT))
                if raw:
                    break
            except BackendError as exc:
                if exc.status in (404, 405, 501):
                    continue
                raise

        items: list[Any] = []
        if isinstance(raw, list):
            items = raw
        elif isinstance(raw, dict):
            for key in ("apps", "data", "items", "applications"):
                if isinstance(raw.get(key), list):
                    items = raw[key]
                    break

        normalized: list[dict[str, Any]] = []
        seen_pkgs: set[str] = set()
        for entry in items[:MAX_APPS]:
            if not isinstance(entry, dict):
                continue
            pkg = str(entry.get("packageName") or entry.get("id") or entry.get("appId") or "").strip()
            name = sanitize_text(entry.get("name") or entry.get("appName") or entry.get("label") or pkg, 64)
            if not pkg or not _PKG_RE.match(pkg) or pkg in seen_pkgs:
                continue
            seen_pkgs.add(pkg)
            normalized.append({"name": name or pkg, "package": pkg, "installed": True})

        normalized.sort(key=lambda a: a["name"].lower())
        return normalized

    def launch_app(self, package: str) -> Any:
        pkg = validate_package(package)
        return self._with_wake_retry(
            lambda: self._request_json("POST", f"/v1/FireTV/app/{urllib.parse.quote(pkg)}", timeout=API_TIMEOUT)
        )

    def voice_command(self, action: str) -> Any:
        if action not in ("start", "stop"):
            raise ValueError("action must be start or stop")
        return self._with_wake_retry(
            lambda: self._request_json(
                "POST",
                f"/v1/FireTV/voiceCommand?action={action}",
                timeout=API_TIMEOUT,
            )
        )


def _adb_binary() -> str | None:
    return shutil.which("adb")


def _adb_target(host: str, adb_port: int) -> str:
    clean_host = validate_host(host)
    clean_port = validate_port(adb_port, DEFAULT_ADB_PORT)
    return f"{url_host(clean_host)}:{clean_port}"


def _adb_verify_destination(adb: str, target: str, expected_serial: str = "") -> str:
    """Connect and verify ADB device authorization + serial before sending any input."""
    subprocess.run([adb, "connect", target], capture_output=True, text=True, timeout=3, check=False)
    state_res = subprocess.run(
        [adb, "-s", target, "get-state"],
        capture_output=True,
        text=True,
        timeout=3,
        check=False,
    )
    if state_res.returncode != 0 or state_res.stdout.strip() != "device":
        raise BackendError(
            "adb_unauthorized",
            f"ADB target {target} is not authorized or offline. Enable ADB debugging and accept the prompt on the TV.",
        )
    serial_res = subprocess.run(
        [adb, "-s", target, "shell", "getprop", "ro.serialno"],
        capture_output=True,
        text=True,
        timeout=3,
        check=False,
    )
    actual_serial = sanitize_text(serial_res.stdout.strip(), 64) if serial_res.returncode == 0 else ""
    if not actual_serial:
        raise BackendError("adb_identity_unknown", f"Could not verify ADB serial number for {target}.")
    if expected_serial and not secrets.compare_digest(actual_serial, expected_serial):
        raise BackendError(
            "adb_identity_mismatch",
            f"ADB target {target} serial mismatch. Disable and re-enable ADB for this device after verifying it.",
        )
    return actual_serial


def verify_adb_destination(host: str, adb_port: int, expected_serial: str = "") -> str:
    """Verify ADB binary availability, device authorization, and serial for explicit opt-in."""
    adb = _adb_binary()
    if not adb:
        raise BackendError("adb_unavailable", "adb binary not found on PATH.")
    target = _adb_target(host, adb_port)
    return _adb_verify_destination(adb, target, expected_serial=expected_serial)


def try_adb_fallback(
    host: str,
    adb_port: int,
    action_name: str = "",
    text: str = "",
    package: str = "",
    expected_serial: str = "",
) -> bool:
    """Optional fallback when explicitly opted-in for a device and destination is verified."""
    adb = _adb_binary()
    if not adb or not expected_serial:
        return False
    try:
        target = _adb_target(host, adb_port)
        _adb_verify_destination(adb, target, expected_serial=expected_serial)
        if package:
            if package == "settings":
                res = subprocess.run(
                    [adb, "-s", target, "shell", "am", "start", "-a", "android.settings.SETTINGS"],
                    capture_output=True,
                    text=True,
                    timeout=4,
                    check=False,
                )
                return res.returncode == 0
            res = subprocess.run(
                [adb, "-s", target, "shell", "monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1"],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            return res.returncode == 0
        if text:
            # Android input text cannot reliably represent arbitrary Unicode or literal %s.
            if not text.isascii() or "%" in text or any(ord(c) < 32 or ord(c) == 127 for c in text):
                return False
            escaped = text.replace(" ", "%s")
            command = "input text " + shlex.quote(escaped) + "\n"
            res = subprocess.run(
                [adb, "-s", target, "shell", "sh"],
                input=command,
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            return res.returncode == 0
        if action_name in ADB_KEYCODES:
            res = subprocess.run(
                [adb, "-s", target, "shell", "input", "keyevent", ADB_KEYCODES[action_name]],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            return res.returncode == 0
    except Exception:
        return False
    return False


def _hosts_match(url_hostname: str, expected_host: str) -> bool:
    try:
        return ipaddress.ip_address(url_hostname) == ipaddress.ip_address(expected_host)
    except ValueError:
        return url_hostname.lower() == expected_host.lower()


def _fetch_dial_description(url: str, expected_host: str | None = None) -> dict[str, Any]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() != "http" or not parsed.hostname or parsed.username or parsed.password:
        return {}
    host = validate_host(parsed.hostname)
    if expected_host is not None:
        clean_expected = validate_host(expected_host)
        if not _hosts_match(host, clean_expected):
            return {}
    port = validate_port(parsed.port or 80, 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"

    dial_port = DEFAULT_DIAL_PORT
    conn = http.client.HTTPConnection(host, port, timeout=1.5)
    try:
        conn.request("GET", path, headers={"User-Agent": USER_AGENT})
        resp = conn.getresponse()
        # Reject redirects and non-200 responses so a LAN responder cannot bounce elsewhere.
        if resp.status != 200:
            return {}
        app_url = resp.getheader("Application-URL") or ""
        if app_url:
            app_parsed = urllib.parse.urlparse(app_url)
            if (
                app_parsed.scheme.lower() == "http"
                and (not app_parsed.hostname or _hosts_match(validate_host(app_parsed.hostname), host))
                and app_parsed.port
            ):
                dial_port = validate_port(app_parsed.port, DEFAULT_DIAL_PORT)
        raw = resp.read(32769)
        if len(raw) > 32768:
            return {}
        body = raw.decode("utf-8", errors="replace")
    finally:
        conn.close()

    root = ET.fromstring(body)
    friendly = ""
    manufacturer = ""
    model = ""
    udn = ""
    for elem in root.iter():
        tag = elem.tag.split("}")[-1]
        val = (elem.text or "").strip()
        if tag == "friendlyName" and val:
            friendly = val
        elif tag == "manufacturer" and val:
            manufacturer = val
        elif tag == "modelName" and val:
            model = val
        elif tag == "UDN" and val:
            udn = val

    if "amazon" not in manufacturer.lower() and "fire" not in friendly.lower() and not model.upper().startswith("AFT"):
        return {}

    return {
        "id": f"ftv-{udn or host}",
        "host": host,
        "port": DEFAULT_API_PORT,
        "dialPort": dial_port,
        "adbPort": DEFAULT_ADB_PORT,
        "name": sanitize_text(friendly or host, 80),
        "model": sanitize_text(model, 48),
        "deviceType": classify_device_type(model, friendly),
        "udn": sanitize_text(udn, 80),
        "source": "ssdp",
    }


def _discover_ssdp(timeout: float = 1.6) -> list[dict[str, Any]]:
    queries = [
        "urn:dial-multiscreen-org:service:dial:1",
        "urn:schemas-upnp-org:device:tvdevice:1",
    ]
    found: dict[str, dict[str, Any]] = {}
    locations: dict[str, str] = {}
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.settimeout(timeout)
        for st in queries:
            msg = "\r\n".join([
                "M-SEARCH * HTTP/1.1",
                "HOST: 239.255.255.250:1900",
                'MAN: "ssdp:discover"',
                "MX: 1",
                f"ST: {st}",
                "",
                "",
            ]).encode("ascii")
            sock.sendto(msg, ("239.255.255.250", 1900))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                break
            responder_ip = addr[0] if addr else ""
            if not responder_ip:
                continue
            text = data.decode("utf-8", errors="replace")
            for line in text.splitlines():
                if line.lower().startswith("location:"):
                    loc = line.split(":", 1)[1].strip()
                    if loc.lower().startswith("http://") and loc not in locations:
                        locations[loc] = responder_ip
    except OSError:
        pass
    finally:
        sock.close()

    for loc, responder_ip in list(locations.items())[:16]:
        try:
            dev = _fetch_dial_description(loc, expected_host=responder_ip)
            if dev:
                found[dev["host"]] = dev
        except Exception:
            continue
    return list(found.values())


def _parse_avahi_txt(raw_txt: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for token in re.findall(r'"([^"]*)"', raw_txt):
        if "=" in token:
            k, v = token.split("=", 1)
            out[k] = v
    return out


def _discover_mdns() -> list[dict[str, Any]]:
    avahi = shutil.which("avahi-browse")
    if not avahi:
        return []
    try:
        res = subprocess.run(
            [avahi, "-a", "-t", "-r", "-p"],
            capture_output=True,
            text=True,
            timeout=3.5,
            check=False,
        )
    except Exception:
        return []

    by_host: dict[str, dict[str, Any]] = {}
    for line in res.stdout.splitlines():
        if not line.startswith("="):
            continue
        parts = line.split(";")
        if len(parts) < 10:
            continue
        proto, svc_name, svc_type, _domain, _hostname, addr, port_str, txt_raw = (
            parts[2], parts[3], parts[4], parts[5], parts[6], parts[7], parts[8], parts[9]
        )
        if proto != "IPv4" or not addr:
            continue
        try:
            host = validate_host(addr)
        except BackendError:
            continue

        txt = _parse_avahi_txt(txt_raw)
        is_amazon = "amazon" in svc_type.lower() or "amzn" in svc_name.lower() or "fire tv" in txt.get("n", "").lower() or "fire tv" in txt.get("DN", "").lower()
        is_adb = svc_type == "_adb._tcp"
        if not (is_amazon or is_adb):
            continue

        entry = by_host.setdefault(host, {
            "id": f"ftv-{host}",
            "host": host,
            "port": DEFAULT_API_PORT,
            "dialPort": DEFAULT_DIAL_PORT,
            "adbPort": DEFAULT_ADB_PORT,
            "name": host,
            "model": "",
            "deviceType": "fire_tv_stick",
            "udn": "",
            "source": "mdns",
        })
        if is_amazon:
            name = txt.get("n") or txt.get("DN") or ""
            if name:
                entry["name"] = sanitize_text(name, 80)
                entry["deviceType"] = classify_device_type(entry.get("model", ""), name)
            if txt.get("u"):
                entry["udn"] = sanitize_text(txt["u"], 80)
                entry["id"] = f"ftv-{entry['udn']}"
        elif is_adb:
            try:
                entry["adbPort"] = validate_port(port_str, DEFAULT_ADB_PORT)
            except BackendError:
                pass

    # Only keep ADB-only entries if we already saw Amazon info on that host or DIAL responds on 60000/8009
    confirmed: list[dict[str, Any]] = []
    for host, dev in by_host.items():
        if dev["name"] != host or dev["udn"]:
            confirmed.append(dev)
            continue
        try:
            dial_info = _fetch_dial_description(f"http://{url_host(host)}:60000/dd.xml")
            if dial_info:
                dial_info["adbPort"] = dev["adbPort"]
                confirmed.append(dial_info)
        except Exception:
            pass
    return confirmed


def discover_devices() -> list[dict[str, Any]]:
    """Discover Amazon Fire TV / streaming devices on the local network."""
    merged: dict[str, dict[str, Any]] = {}
    for dev in _discover_mdns():
        merged[dev["host"]] = dev
    for dev in _discover_ssdp():
        existing = merged.get(dev["host"])
        if existing:
            for k in ("name", "model", "deviceType", "udn", "dialPort"):
                if dev.get(k):
                    existing[k] = dev[k]
        else:
            merged[dev["host"]] = dev

    for dev in merged.values():
        if not dev.get("model"):
            try:
                dial = _fetch_dial_description(f"http://{url_host(dev['host'])}:60000/dd.xml")
                if dial:
                    for k in ("name", "model", "deviceType", "dialPort"):
                        if dial.get(k):
                            dev[k] = dial[k]
            except Exception:
                pass
    return list(merged.values())


def probe_device(host: str, port: int = DEFAULT_API_PORT, dial_port: int = DEFAULT_DIAL_PORT) -> dict[str, Any]:
    """Probe a Fire TV IP/hostname for DIAL metadata and port reachability."""
    clean_host = validate_host(host)
    explicit_dial_port = validate_port(dial_port, DEFAULT_DIAL_PORT)
    info: dict[str, Any] = {
        "host": clean_host,
        "port": validate_port(port, DEFAULT_API_PORT),
        "dialPort": explicit_dial_port,
        "adbPort": DEFAULT_ADB_PORT,
        "name": clean_host,
        "model": "",
        "deviceType": "fire_tv_stick",
        "udn": "",
        "source": "manual",
    }
    candidate_ports = [60000]
    if explicit_dial_port not in candidate_ports:
        candidate_ports.append(explicit_dial_port)
    for probe_port in candidate_ports:
        try:
            dial = _fetch_dial_description(f"http://{url_host(clean_host)}:{probe_port}/dd.xml")
            if dial:
                info.update(dial)
                info["port"] = validate_port(port, DEFAULT_API_PORT)
                info["dialPort"] = explicit_dial_port
                info["source"] = "manual"
                break
        except Exception:
            continue
    return info


class PureWebSocketClient:
    """Minimal RFC 6455 TLS WebSocket client for Alexa voice streaming (wss://...:9090/)."""

    def __init__(self, host: str, port: int = DEFAULT_VOICE_PORT, fingerprint: str = ""):
        self.fingerprint = fingerprint
        self.host = validate_host(host)
        self.port = validate_port(port, DEFAULT_VOICE_PORT)
        self.sock: ssl.SSLSocket | None = None

    def connect(self, timeout: float = 5.0) -> None:
        if not self.fingerprint:
            raise BackendError("identity_untrusted", "Verify and trust the voice certificate fingerprint first; see README.")
        raw_sock = socket.create_connection((self.host, self.port), timeout=timeout)
        try:
            self.sock = _unverified_ssl_context().wrap_socket(raw_sock, server_hostname=self.host)
            verify_peer_fingerprint(self.sock, self.fingerprint)
        except Exception:
            raw_sock.close()
            if self.sock:
                self.sock.close()
                self.sock = None
            raise
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET / HTTP/1.1\r\n"
            f"Host: {url_host(self.host)}:{self.port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        ).encode("ascii")
        self.sock.sendall(req)

        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise BackendError("voice_ws_closed", "Voice WebSocket handshake closed early.")
            buf += chunk
            if len(buf) > 16384:
                raise BackendError("voice_ws_error", "Voice WebSocket handshake header too large.")

        header_text = buf.split(b"\r\n\r\n", 1)[0].decode("latin-1")
        status_line = header_text.splitlines()[0] if header_text else ""
        if "101" not in status_line:
            raise BackendError("voice_ws_rejected", f"Voice WebSocket rejected: {sanitize_text(status_line, 80)}")

        expected_accept = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")
        if expected_accept.lower() not in header_text.lower():
            raise BackendError("voice_ws_accept", "Invalid Sec-WebSocket-Accept from device.")

    @staticmethod
    def encode_frame(payload: bytes, opcode: int = 0x2) -> bytes:
        mask = secrets.token_bytes(4)
        length = len(payload)
        header = bytearray([0x80 | (opcode & 0x0F)])
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(length.to_bytes(2, "big"))
        else:
            header.append(0x80 | 127)
            header.extend(length.to_bytes(8, "big"))
        header.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        return bytes(header) + masked

    def send_binary(self, payload: bytes) -> None:
        if not self.sock:
            raise BackendError("voice_ws_closed", "Voice WebSocket is not connected.")
        self.sock.sendall(self.encode_frame(payload, opcode=0x2))

    def close(self) -> None:
        if self.sock:
            try:
                self.sock.sendall(self.encode_frame(b"", opcode=0x8))
            except Exception:
                pass
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None


def _pick_audio_recorder() -> list[str]:
    if shutil.which("pw-record"):
        return ["pw-record", "--rate", str(VOICE_SAMPLE_RATE), "--channels", "1", "--format", "s16", "-"]
    if shutil.which("parecord"):
        return ["parecord", "--rate", str(VOICE_SAMPLE_RATE), "--channels", "1", "--format", "s16le", "--raw"]
    if shutil.which("arecord"):
        return ["arecord", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(VOICE_SAMPLE_RATE), "-c", "1", "-"]
    raise BackendError("no_audio_recorder", "No microphone recorder found (pw-record, parecord, or arecord).")


def stream_voice_session(client: FireTVRestClient, emit_event) -> None:
    """Record live microphone PCM and stream to Alexa until stdin 'stop'/EOF or SIGTERM."""
    rec_cmd = _pick_audio_recorder()
    stop_flag = False

    def _handle_sig(_signum, _frame):
        nonlocal stop_flag
        stop_flag = True

    old_term = signal.signal(signal.SIGTERM, _handle_sig)
    old_int = signal.signal(signal.SIGINT, _handle_sig)

    ws = PureWebSocketClient(client.host, DEFAULT_VOICE_PORT, client.voice_fingerprint)
    rec_proc = None
    streamed = False
    started = False
    try:
        try:
            client.voice_command("start")
        except Exception as exc:
            # Only these errors prove no HTTP request was sent. Any other
            # failure may follow an executed start, including an HTTP error,
            # malformed response, or an oversized response.
            pre_request = isinstance(exc, BackendError) and exc.code in (
                "identity_untrusted", "identity_mismatch", "invalid_fingerprint", "connect_failed"
            )
            if not pre_request:
                try:
                    client.voice_command("stop")
                except Exception:
                    detail = " Voice cleanup also failed; check the TV."
                else:
                    detail = " A best-effort stop was sent; check the TV."
                if isinstance(exc, BackendError):
                    exc.message += detail
                    exc.args = (exc.message,)
                else:
                    exc.args = (str(exc) + detail,)
            raise
        started = True
        ws.connect()
        rec_proc = subprocess.Popen(
            rec_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        emit_event({"ok": True, "state": "listening"})

        start_time = time.monotonic()
        assert rec_proc.stdout is not None
        rec_fd = rec_proc.stdout.fileno()
        stdin_fd = sys.stdin.fileno()

        while not stop_flag and (time.monotonic() - start_time) < VOICE_MAX_SECONDS:
            watch_fds = [rec_fd]
            if not sys.stdin.closed:
                watch_fds.append(stdin_fd)
            ready, _, _ = select.select(watch_fds, [], [], 0.1)
            if stdin_fd in ready:
                line = os.read(stdin_fd, 256)
                if not line or b"stop" in line.lower():
                    stop_flag = True
                    break
            if rec_fd in ready:
                chunk = os.read(rec_fd, VOICE_CHUNK_BYTES)
                if not chunk:
                    raise BackendError("recorder_stopped", "Microphone recorder stopped unexpectedly.")
                ws.send_binary(chunk)
                streamed = True

        # Send 500ms trailing silence so Alexa closes the utterance cleanly.
        if streamed:
            try:
                ws.send_binary(bytes(VOICE_SAMPLE_RATE))
            except Exception:
                pass
    finally:
        if rec_proc is not None:
            try:
                rec_proc.terminate()
                rec_proc.wait(timeout=1.5)
            except Exception:
                try:
                    rec_proc.kill()
                except Exception:
                    pass
        ws.close()
        try:
            if started:
                client.voice_command("stop")
        finally:
            signal.signal(signal.SIGTERM, old_term)
            signal.signal(signal.SIGINT, old_int)
    emit_event({"ok": True, "state": "stopped" if streamed else "cancelled"})
