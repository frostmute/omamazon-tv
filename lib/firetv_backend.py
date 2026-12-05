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
import hashlib
import http.client
import ipaddress
import json
import os
import re
import secrets
import select
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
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
    {"name": "Prime Video", "package": "com.amazon.avod", "icon": "󰸪"},
    {"name": "Netflix", "package": "com.netflix.ninja", "icon": "󰝆"},
    {"name": "YouTube", "package": "com.amazon.firetv.youtube", "icon": "󰗃"},
    {"name": "Disney+", "package": "com.disney.disneyplus", "icon": "󰄙"},
]

DEFAULT_PRO_BUTTONS = [
    {"slot": "btn1", "label": "Plex", "kind": "app", "value": "com.plexapp.android"},
    {"slot": "btn2", "label": "Settings", "kind": "action", "value": "settings"},
]

CURATED_APPS = [
    {"name": "Prime Video", "package": "com.amazon.avod"},
    {"name": "Netflix", "package": "com.netflix.ninja"},
    {"name": "YouTube", "package": "com.amazon.firetv.youtube"},
    {"name": "Disney+", "package": "com.disney.disneyplus"},
    {"name": "Hulu", "package": "com.hulu.plus"},
    {"name": "Max", "package": "com.wbd.stream"},
    {"name": "Apple TV+", "package": "com.apple.atve.amazon.appletv"},
    {"name": "Plex", "package": "com.plexapp.android"},
    {"name": "Spotify", "package": "com.spotify.tv.android"},
    {"name": "Twitch", "package": "tv.twitch.android.viewer"},
    {"name": "Peacock", "package": "com.peacocktv.peacockandroid"},
    {"name": "Paramount+", "package": "com.cbs.ott"},
    {"name": "Tubi", "package": "com.tubitv"},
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

    def _default_data(self) -> dict[str, Any]:
        return {
            "version": 1,
            "activeDeviceId": "",
            "devices": [],
            "presets": [dict(p) for p in DEFAULT_PRESET_APPS],
            "proButtons": [dict(b) for b in DEFAULT_PRO_BUTTONS],
        }

    def load(self) -> dict[str, Any]:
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

    def save(self, data: dict[str, Any]) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.state_dir, 0o700)
        except OSError:
            pass
        tmp_path = self.config_path.with_suffix(".tmp")
        fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")
        os.replace(tmp_path, self.config_path)
        try:
            os.chmod(self.config_path, 0o600)
        except OSError:
            pass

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
        return devices[0]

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
            existing["host"] = host
            if incoming.get("name"):
                existing["name"] = sanitize_text(incoming["name"], 80)
            if incoming.get("model"):
                existing["model"] = sanitize_text(incoming["model"], 48)
            if incoming.get("deviceType"):
                existing["deviceType"] = sanitize_text(incoming["deviceType"], 32)
            if incoming.get("udn"):
                existing["udn"] = sanitize_text(incoming["udn"], 80)
            if incoming.get("port"):
                existing["port"] = validate_port(incoming["port"], DEFAULT_API_PORT)
            if incoming.get("dialPort"):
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


class FireTVRestClient:
    """Zero-dependency client for Amazon Fire TV local REST + DIAL protocols."""

    def __init__(
        self,
        host: str,
        port: int = DEFAULT_API_PORT,
        dial_port: int = DEFAULT_DIAL_PORT,
        client_token: str = "",
        api_key: str = API_KEY,
    ):
        self.host = validate_host(host)
        self.port = validate_port(port, DEFAULT_API_PORT)
        self.dial_port = validate_port(dial_port, DEFAULT_DIAL_PORT)
        self.client_token = client_token
        self.api_key = api_key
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
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        timeout: float = API_TIMEOUT,
        include_token: bool = True,
    ) -> Any:
        url = f"{self.base_url}{path}"
        body = None
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
        elif method == "POST":
            body = b""
        req = urllib.request.Request(
            url,
            data=body,
            method=method,
            headers=self._headers(include_token=include_token, has_body=payload is not None),
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=self._ssl_ctx) as resp:
                raw = resp.read(MAX_RESPONSE_BYTES + 1)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise BackendError("response_too_large", "Device response exceeded size limit.")
                if not raw:
                    return None
                text = raw.decode("utf-8", errors="replace").strip()
                if not text:
                    return None
                try:
                    return json.loads(text)
                except json.JSONDecodeError:
                    return {"raw": sanitize_text(text, 256)}
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read(512).decode("utf-8", errors="replace")
            except Exception:
                pass
            finally:
                try:
                    exc.close()
                except Exception:
                    pass
            if exc.code in (401, 403):
                raise BackendError(
                    "auth_error",
                    "Pairing token missing or rejected by Fire TV. Please pair again.",
                    status=exc.code,
                ) from exc
            raise BackendError(
                "http_error",
                f"Fire TV HTTP {exc.code}: {sanitize_text(err_body or exc.reason, 120)}",
                status=exc.code,
            ) from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
            raise BackendError("connection_error", f"Could not reach Fire TV: {exc}") from exc

    def dial_state(self) -> str:
        req = urllib.request.Request(self.dial_url, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=DIAL_TIMEOUT) as resp:
                raw = resp.read(16384).decode("utf-8", errors="replace")
            root = ET.fromstring(raw)
            for elem in root.iter():
                if elem.tag.endswith("state") and elem.text:
                    return elem.text.strip().lower()
        except Exception:
            return "unknown"
        return "unknown"

    def wake_up(self) -> bool:
        req = urllib.request.Request(
            self.dial_url,
            data=b"",
            method="POST",
            headers={"Content-Type": "text/plain; charset=utf-8", "User-Agent": USER_AGENT},
        )
        try:
            with urllib.request.urlopen(req, timeout=DIAL_TIMEOUT) as resp:
                _ = resp.read(1024)
            time.sleep(WAKE_SETTLE_SECONDS)
            return True
        except Exception:
            return False

    def _with_wake_retry(self, fn):
        try:
            return fn()
        except BackendError as exc:
            if exc.code != "connection_error":
                raise
            if self.wake_up():
                return fn()
            raise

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

        return self._with_wake_retry(
            lambda: self._request_json(
                "POST",
                f"/v1/FireTV?action={urllib.parse.quote(mapped)}",
                payload={"keyActionType": key_type},
                timeout=COMMAND_TIMEOUT,
            )
        )

    def send_text(self, text: str) -> Any:
        cleaned = str(text or "")
        if len(cleaned) > MAX_TEXT_LEN:
            cleaned = cleaned[:MAX_TEXT_LEN]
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


def try_adb_fallback(host: str, adb_port: int, action_name: str = "", text: str = "", package: str = "") -> bool:
    """Optional fallback when system `adb` is installed and ADB debugging is enabled."""
    adb = _adb_binary()
    if not adb:
        return False
    target = f"{host}:{adb_port}"
    try:
        subprocess.run([adb, "connect", target], capture_output=True, text=True, timeout=3, check=False)
        if package:
            res = subprocess.run(
                [adb, "-s", target, "shell", "monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1"],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            return res.returncode == 0
        if text:
            escaped = text.replace(" ", "%s")
            res = subprocess.run(
                [adb, "-s", target, "shell", "input", "text", escaped],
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


def _fetch_dial_description(url: str) -> dict[str, Any]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "http" or not parsed.hostname:
        return {}
    host = validate_host(parsed.hostname)
    dial_port = DEFAULT_DIAL_PORT
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=1.5) as resp:
        app_url = resp.headers.get("Application-URL") or ""
        if app_url:
            app_parsed = urllib.parse.urlparse(app_url)
            if app_parsed.port:
                dial_port = app_parsed.port
        body = resp.read(32768).decode("utf-8", errors="replace")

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
    locations: set[str] = set()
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
                data, _addr = sock.recvfrom(4096)
            except socket.timeout:
                break
            text = data.decode("utf-8", errors="replace")
            for line in text.splitlines():
                if line.lower().startswith("location:"):
                    loc = line.split(":", 1)[1].strip()
                    if loc.startswith("http://") and loc not in locations:
                        locations.add(loc)
    except OSError:
        pass
    finally:
        sock.close()

    for loc in list(locations)[:16]:
        try:
            dev = _fetch_dial_description(loc)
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
    info: dict[str, Any] = {
        "host": clean_host,
        "port": validate_port(port, DEFAULT_API_PORT),
        "dialPort": validate_port(dial_port, DEFAULT_DIAL_PORT),
        "adbPort": DEFAULT_ADB_PORT,
        "name": clean_host,
        "model": "",
        "deviceType": "fire_tv_stick",
        "udn": "",
        "source": "manual",
    }
    try:
        dial = _fetch_dial_description(f"http://{url_host(clean_host)}:60000/dd.xml")
        if dial:
            info.update(dial)
            info["source"] = "manual"
    except Exception:
        pass
    return info


class PureWebSocketClient:
    """Minimal RFC 6455 TLS WebSocket client for Alexa voice streaming (wss://...:9090/)."""

    def __init__(self, host: str, port: int = DEFAULT_VOICE_PORT):
        self.host = validate_host(host)
        self.port = validate_port(port, DEFAULT_VOICE_PORT)
        self.sock: ssl.SSLSocket | None = None

    def connect(self, timeout: float = 5.0) -> None:
        raw_sock = socket.create_connection((self.host, self.port), timeout=timeout)
        ctx = _unverified_ssl_context()
        self.sock = ctx.wrap_socket(raw_sock, server_hostname=self.host)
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

    ws = PureWebSocketClient(client.host, DEFAULT_VOICE_PORT)
    rec_proc = None
    try:
        client.voice_command("start")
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
                    break
                ws.send_binary(chunk)

        # Send 500ms trailing silence so Alexa closes the utterance cleanly.
        ws.send_binary(bytes(VOICE_SAMPLE_RATE))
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
            client.voice_command("stop")
        except Exception:
            pass
        signal.signal(signal.SIGTERM, old_term)
        signal.signal(signal.SIGINT, old_int)
        emit_event({"ok": True, "state": "stopped"})
