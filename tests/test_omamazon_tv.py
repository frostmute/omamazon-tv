"""Unit and mock-integration tests for Omamazon TV backend and plugin safety."""

from __future__ import annotations

import http.server
import json
import os
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

import firetv_backend as fb  # noqa: E402


class ValidationAndSanitizationTests(unittest.TestCase):
    def test_validate_host_accepts_ipv4_ipv6_and_hostname(self) -> None:
        self.assertEqual(fb.validate_host("10.0.0.3"), "10.0.0.3")
        self.assertEqual(fb.validate_host("firetv.local"), "firetv.local")
        self.assertEqual(fb.validate_host("[fe80::1]"), "fe80::1")

    def test_validate_host_rejects_injection(self) -> None:
        for bad in ("", "10.0.0.3/admin", "user@10.0.0.3", "10.0.0.3;rm -rf", "host name"):
            with self.assertRaises(fb.BackendError):
                fb.validate_host(bad)

    def test_validate_package(self) -> None:
        self.assertEqual(fb.validate_package("com.netflix.ninja"), "com.netflix.ninja")
        self.assertEqual(fb.validate_package("settings"), "settings")
        for bad in ("", "../etc/passwd", "com.netflix ninja", "com.netflix?a=1"):
            with self.assertRaises(fb.BackendError):
                fb.validate_package(bad)

    def test_validate_pin(self) -> None:
        self.assertEqual(fb.validate_pin("1234"), "1234")
        self.assertEqual(fb.validate_pin("A1B2"), "A1B2")
        for bad in ("", "12", "123456789", "12-4"):
            with self.assertRaises(fb.BackendError):
                fb.validate_pin(bad)

    def test_sanitize_text_strips_controls_and_caps_length(self) -> None:
        dirty = "Fire TV\n\x00<img src='https://example.invalid/x'>\tStick"
        cleaned = fb.sanitize_text(dirty, max_len=24)
        self.assertNotIn("\n", cleaned)
        self.assertNotIn("\x00", cleaned)
        self.assertLessEqual(len(cleaned), 24)

    def test_qml_uses_plain_text_and_sanitizes_tooltips(self) -> None:
        panel_src = (ROOT / "Panel.qml").read_text(encoding="utf-8")
        widget_src = (ROOT / "BarWidget.qml").read_text(encoding="utf-8")
        client_src = (ROOT / "RemoteClient.qml").read_text(encoding="utf-8")
        self.assertIn("textFormat: Text.PlainText", panel_src)
        self.assertIn("sanitizeMarkup", client_src)
        self.assertIn("remoteClient.activeName", widget_src)


class ConfigStoreTests(unittest.TestCase):
    def test_config_store_permissions_and_redaction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = fb.ConfigStore(Path(tmp) / "state")
            data = store.load()
            dev = store.upsert_device(
                data,
                {
                    "host": "10.0.0.3",
                    "name": "Living Room Stick",
                    "model": "AFTKM",
                    "udn": "uuid:abc",
                    "clientToken": "SECRET_TOKEN",
                },
            )
            store.save(data)
            mode = os.stat(store.config_path).st_mode & 0o777
            self.assertEqual(mode, 0o600)

            pub = store.public_device(dev)
            self.assertTrue(pub["paired"])
            self.assertNotIn("clientToken", pub)
            self.assertEqual(pub["modelLabel"], "Fire TV Stick 4K Max (2nd Gen)")


class WebSocketFramingTests(unittest.TestCase):
    def test_encode_frame_short_and_extended(self) -> None:
        short = fb.PureWebSocketClient.encode_frame(b"hello", opcode=0x2)
        self.assertEqual(short[0], 0x82)
        self.assertEqual(short[1], 0x80 | 5)
        mask = short[2:6]
        unmasked = bytes(b ^ mask[i % 4] for i, b in enumerate(short[6:]))
        self.assertEqual(unmasked, b"hello")

        medium_payload = b"x" * 320
        medium = fb.PureWebSocketClient.encode_frame(medium_payload, opcode=0x2)
        self.assertEqual(medium[0], 0x82)
        self.assertEqual(medium[1], 0x80 | 126)
        self.assertEqual(int.from_bytes(medium[2:4], "big"), 320)


class MockFireTVServerTests(unittest.TestCase):
    def test_rest_client_pairing_commands_and_dial_wake(self) -> None:
        recorded: list[tuple[str, str, dict | None]] = []

        class DialHandler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                recorded.append(("DIAL_POST", self.path, None))
                self.send_response(201)
                self.end_headers()

            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"<service><state>running</state></service>")

            def log_message(self, fmt, *args):
                pass

        class ApiHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                recorded.append(("API_GET", self.path, None))
                if self.path == "/v1/FireTV/appsV2":
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(json.dumps([
                        {"appName": "Prime Video", "packageName": "com.amazon.avod"},
                        {"appName": "<img src=x>BadApp", "packageName": "com.example.bad"},
                    ]).encode())
                else:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'{"status":"ok"}')

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                body = json.loads(raw.decode()) if raw else None
                recorded.append(("API_POST", self.path, body))
                if self.path == "/v1/FireTV/pin/verify":
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'{"description":"tok-999"}')
                elif self.path == "/v1/FireTV/text":
                    self.send_response(404)
                    self.end_headers()
                else:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"{}")

            def log_message(self, fmt, *args):
                pass

        dial_srv = http.server.HTTPServer(("127.0.0.1", 0), DialHandler)
        api_srv = http.server.HTTPServer(("127.0.0.1", 0), ApiHandler)

        with tempfile.TemporaryDirectory() as tmp:
            cert = Path(tmp) / "cert.pem"
            key = Path(tmp) / "key.pem"
            subprocess.run(
                [
                    "openssl", "req", "-x509", "-newkey", "rsa:2048",
                    "-keyout", str(key), "-out", str(cert),
                    "-days", "1", "-nodes", "-subj", "/CN=127.0.0.1",
                ],
                check=True,
                capture_output=True,
            )
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(certfile=str(cert), keyfile=str(key))
            api_srv.socket = ctx.wrap_socket(api_srv.socket, server_side=True)

            t1 = threading.Thread(target=dial_srv.serve_forever, daemon=True)
            t2 = threading.Thread(target=api_srv.serve_forever, daemon=True)
            t1.start()
            t2.start()
            try:
                client = fb.FireTVRestClient(
                    "127.0.0.1",
                    port=api_srv.server_address[1],
                    dial_port=dial_srv.server_address[1],
                )
                client.pair_start("Test Omarchy")
                token = client.pair_verify("4321")
                self.assertEqual(token, "tok-999")

                client.send_action("dpad_up")
                client.send_action("fast_forward")
                client.send_action("ring_remotes")
                client.send_text("the expanse")
                apps = client.get_apps()
                client.launch_app("com.amazon.avod")

                paths = [r[1] for r in recorded]
                self.assertIn("/v1/FireTV/pin/display", paths)
                self.assertIn("/v1/FireTV/pin/verify", paths)
                self.assertIn("/v1/FireTV?action=dpad_up", paths)
                self.assertIn("/v1/media?action=scan", paths)
                self.assertIn("/v1/FireTV/ringRemotes", paths)
                self.assertIn("/v1/FireTV/text", paths)
                self.assertIn("/v1/FireTV/keyboard", paths)
                self.assertIn("/v1/FireTV/app/com.amazon.avod", paths)
                self.assertEqual(len(apps), 2)
            finally:
                dial_srv.shutdown()
                api_srv.shutdown()
                dial_srv.server_close()
                api_srv.server_close()


class CliEndToEndTests(unittest.TestCase):
    def test_cli_device_lifecycle_and_bindings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cli = str(ROOT / "bin" / "omamazon-tv")
            res = subprocess.run(
                [cli, "--state-dir", tmp, "add-device", "--host", "10.0.0.99", "--name", "Bedroom Stick"],
                capture_output=True,
                text=True,
                check=True,
            )
            payload = json.loads(res.stdout)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["activeDevice"]["name"], "Bedroom Stick")

            bind = subprocess.run(
                [cli, "--state-dir", tmp, "set-binding", "--slot", "btn1", "--label", "YouTube", "--kind", "app", "--value", "com.amazon.firetv.youtube"],
                capture_output=True,
                text=True,
                check=True,
            )
            bind_data = json.loads(bind.stdout)
            self.assertEqual(bind_data["proButtons"][0]["value"], "com.amazon.firetv.youtube")


if __name__ == "__main__":
    unittest.main()
