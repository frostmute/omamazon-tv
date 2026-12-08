"""Unit and mock-integration tests for Omamazon TV backend and plugin safety."""

from __future__ import annotations

import http.server
import hashlib
import json
import os
import re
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
        self.assertIn(".replace(/[<>]/g", client_src)
        self.assertIn("remoteClient.activeName", widget_src)
        self.assertIn("root.vertical", widget_src)
        self.assertIn("root.barSize", widget_src)
        self.assertIn("root.fixedEdge", widget_src)
        self.assertIn("root.barForeground", widget_src)
        self.assertNotIn("PanelKeyCatcher", panel_src)
        for required_key in ("Qt.Key_Return", "Qt.Key_Backspace", "Qt.Key_Space", 't === "h"', 't === "m"', 't === "g"'):
            self.assertIn(required_key, panel_src)

    def test_i18n_catalog_covers_all_qml_keys_with_no_orphans(self) -> None:
        catalog = json.loads((ROOT / "i18n" / "en.json").read_text(encoding="utf-8"))
        used_keys: set[str] = set()
        for qml_name in ("BarWidget.qml", "Panel.qml", "RemoteClient.qml"):
            src = (ROOT / qml_name).read_text(encoding="utf-8")
            used_keys.update(re.findall(r'strings\.tn?\(\s*"([^"]+)"', src))

        missing = sorted(used_keys - set(catalog.keys()))
        unused = sorted(set(catalog.keys()) - used_keys)
        self.assertEqual(missing, [], f"Missing i18n keys: {missing}")
        self.assertEqual(unused, [], f"Unused i18n keys: {unused}")

    def test_manifest_and_repo_hygiene(self) -> None:
        manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["schemaVersion"], 1)
        self.assertFalse(manifest["id"].startswith("omarchy."))
        self.assertIn("bar-widget", manifest["kinds"])
        self.assertTrue((ROOT / manifest["entryPoints"]["barWidget"]).is_file())
        self.assertTrue((ROOT / "LICENSE").is_file())
        self.assertTrue((ROOT / "README.md").is_file())
        for path in ROOT.rglob("*"):
            if ".git" in path.parts:
                continue
            self.assertFalse(path.is_symlink(), f"Symlink not allowed: {path}")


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
                if self.path == "/drop":
                    recorded.append(("API_POST", self.path, None))
                    self.connection.shutdown(socket.SHUT_RDWR)
                    self.connection.close()
                    return
                if self.path == "/redirect":
                    self.send_response(307)
                    self.send_header("Location", "https://127.0.0.1:1/leak")
                    self.end_headers()
                    return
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
                elif self.path == "/v1/FireTV?action=volume_up":
                    self.send_response(500)
                    self.end_headers()
                    self.wfile.write(b"Error: java.lang.NullPointerException")
                else:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"{}")

            def log_message(self, fmt, *args):
                pass

        dial_srv = http.server.HTTPServer(("127.0.0.1", 0), DialHandler)
        class QuietHTTPServer(http.server.HTTPServer):
            def handle_error(self, request, client_address):
                pass  # A rejected TLS peer may reset before sending HTTP.

        api_srv = QuietHTTPServer(("127.0.0.1", 0), ApiHandler)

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
                    fingerprint=hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest(),
                )
                mismatch = fb.FireTVRestClient("127.0.0.1", port=api_srv.server_address[1], fingerprint="0" * 64, client_token="secret")
                with self.assertRaises(fb.BackendError) as error:
                    mismatch.status()
                self.assertEqual(error.exception.code, "identity_mismatch")
                self.assertEqual(recorded, [])
                with self.assertRaises(fb.BackendError) as error:
                    client._request_json("POST", "/redirect")
                self.assertEqual(error.exception.code, "redirect_rejected")
                with self.assertRaises(fb.BackendError) as error:
                    client._with_wake_retry(lambda: client._request_json("POST", "/drop"))
                self.assertEqual(error.exception.code, "outcome_unknown")
                self.assertEqual(sum(row[1] == "/drop" for row in recorded), 1)
                client.pair_start("Test Omarchy")
                token = client.pair_verify("4321")
                self.assertEqual(token, "tok-999")

                client.send_action("dpad_up")
                client.send_action("fast_forward")
                client.send_action("ring_remotes")
                client.send_text("the expanse")
                apps = client.get_apps()
                client.launch_app("com.amazon.firebat")

                with self.assertRaises(fb.BackendError) as vol_err:
                    client.send_action("volume_up")
                self.assertEqual(vol_err.exception.code, "volume_unsupported")

                paths = [r[1] for r in recorded]
                self.assertIn("/v1/FireTV/pin/display", paths)
                self.assertIn("/v1/FireTV/pin/verify", paths)
                self.assertIn("/v1/FireTV?action=dpad_up", paths)
                self.assertIn("/v1/media?action=scan", paths)
                self.assertIn("/v1/FireTV/ringRemotes", paths)
                self.assertIn("/v1/FireTV/text", paths)
                self.assertIn("/v1/FireTV/keyboard", paths)
                self.assertIn("/v1/FireTV/app/com.amazon.firebat", paths)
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

            preset_bind = subprocess.run(
                [cli, "--state-dir", tmp, "set-binding", "--slot", "preset2", "--label", "Plex", "--kind", "app", "--value", "com.plexapp.android"],
                capture_output=True,
                text=True,
                check=True,
            )
            preset_data = json.loads(preset_bind.stdout)
            self.assertEqual(preset_data["presets"][2]["package"], "com.plexapp.android")

            bad_action = subprocess.run(
                [cli, "--state-dir", tmp, "set-binding", "--slot", "btn2", "--label", "Bogus", "--kind", "action", "--value", "nonexistent_action"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(bad_action.returncode, 0)
            self.assertEqual(json.loads(bad_action.stdout)["error"], "invalid_action")

            bad_preset_kind = subprocess.run(
                [cli, "--state-dir", tmp, "set-binding", "--slot", "preset0", "--label", "Home", "--kind", "action", "--value", "home"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(bad_preset_kind.returncode, 0)
            self.assertEqual(json.loads(bad_preset_kind.stdout)["error"], "invalid_kind")


class ProbeAndVoiceTests(unittest.TestCase):
    def test_probe_device_preserves_explicit_dial_port(self) -> None:
        with mock.patch.object(fb, "_fetch_dial_description", return_value={"host": "10.0.0.3", "dialPort": 8009, "name": "Living Room"}):
            probed = fb.probe_device("10.0.0.3", port=8080, dial_port=8010)
            self.assertEqual(probed["dialPort"], 8010)

    def test_stream_voice_session_does_not_emit_stopped_if_connect_fails(self) -> None:
        events: list[dict] = []
        fake_client = mock.Mock()
        fake_client.host = "10.0.0.3"
        with mock.patch.object(fb, "_pick_audio_recorder", return_value=["pw-record"]), \
             mock.patch.object(fb.PureWebSocketClient, "connect", side_effect=fb.BackendError("voice_ws_closed", "boom")):
            with self.assertRaises(fb.BackendError):
                fb.stream_voice_session(fake_client, events.append)
        self.assertEqual(events, [])
        fake_client.voice_command.assert_any_call("start")
        fake_client.voice_command.assert_any_call("stop")


class AuditRegressionTests(unittest.TestCase):
    def test_discovery_cannot_move_paired_device_or_manual_ports(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = fb.ConfigStore(Path(tmp))
            data = store.load()
            device = store.upsert_device(data, {"host": "10.0.0.1", "udn": "uuid:x", "source": "manual", "port": 8888, "dialPort": 9999})
            device["clientToken"] = "secret"
            store.upsert_device(data, {"host": "10.0.0.2", "udn": "uuid:x", "source": "ssdp", "port": 8080})
            self.assertEqual((device["host"], device["port"], device["dialPort"], device["clientToken"]), ("10.0.0.1", 8888, 9999, "secret"))
            self.assertIsNone(store.get_active_device(data, "missing"))
            device["clientToken"] = ""
            store.upsert_device(data, {"host": "10.0.0.1", "source": "ssdp", "port": 8080, "dialPort": 8009})
            self.assertEqual((device["port"], device["dialPort"]), (8888, 9999))

    def test_probe_keeps_ports(self):
        with mock.patch.object(fb, "_fetch_dial_description", return_value={"port": 8080, "dialPort": 8009}):
            result = fb.probe_device("10.0.0.1", 8888, 9999)
        self.assertEqual((result["port"], result["dialPort"]), (8888, 9999))

    def test_adb_quotes_remote_shell_and_keeps_text_out_of_argv(self):
        command = "x;$(touch /tmp/bad) ' hi"
        shell_run = subprocess.run
        with mock.patch.object(fb, "_adb_binary", return_value="adb"), \
             mock.patch.object(fb, "_adb_verify_destination", return_value="SER123"), \
             mock.patch.object(fb.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            self.assertTrue(fb.try_adb_fallback("10.0.0.1", 5555, text=command, expected_serial="SER123"))
            args, kwargs = run.call_args
            self.assertNotIn(command, str(args))
            parsed = shell_run(["sh", "-c", "set -- " + kwargs["input"].strip() + '; printf "%s\\n" "$@"'], capture_output=True, text=True, check=True)
            self.assertEqual(parsed.stdout.splitlines(), ["input", "text", command.replace(" ", "%s")])
            self.assertFalse(fb.try_adb_fallback("10.0.0.1", 5555, text="é", expected_serial="SER123"))

    def test_text_length_rejected_before_network(self):
        client = fb.FireTVRestClient("10.0.0.1")
        with self.assertRaises(fb.BackendError) as error:
            client.send_text("x" * 1025)
        self.assertEqual(error.exception.code, "text_too_long")
        with mock.patch.object(client, "_with_wake_retry", return_value={}) as send:
            client.send_text("x" * 1024)
            send.assert_called_once()

    def test_cli_unknown_ids_and_private_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = fb.ConfigStore(Path(tmp))
            data = store.load()
            store.upsert_device(data, {"host": "10.0.0.1"})
            store.upsert_device(data, {"host": "10.0.0.2"})
            store.save(data)
            for command in (["select-device"], ["remove-device"], ["unpair"], ["key", "home"], ["text", "--stdin"], ["launch", "settings"], ["apps"]):
                result = subprocess.run([sys.executable, str(ROOT / "bin/omamazon-tv"), "--state-dir", tmp, *command, "--id", "missing"], input='"secret"\n', text=True, capture_output=True)
                self.assertEqual(json.loads(result.stdout)["error"], "not_found", command)
            self.assertEqual(len(store.load()["devices"]), 2)

    def test_voice_start_failure_does_not_emit_success(self):
        events = []
        client = mock.Mock(host="10.0.0.1")
        client.voice_command.side_effect = fb.BackendError("connect_failed", "failed")
        with mock.patch.object(fb, "_pick_audio_recorder", return_value=["recorder"]):
            with self.assertRaises(fb.BackendError):
                fb.stream_voice_session(client, events.append)
        self.assertFalse(any(event.get("state") == "stopped" for event in events))
        client.voice_command.assert_called_once_with("start")

    def test_unpaired_adb_fallback_requires_opt_in_and_serial(self):
        import importlib.machinery
        import importlib.util
        loader = importlib.machinery.SourceFileLoader("omamazon_cli_test", str(ROOT / "bin/omamazon-tv"))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        cli = importlib.util.module_from_spec(spec)
        loader.exec_module(cli)
        with tempfile.TemporaryDirectory() as tmp:
            store = fb.ConfigStore(Path(tmp))
            data = store.load()
            dev = store.upsert_device(data, {"host": "10.0.0.1"})
            store.save(data)
            with mock.patch.object(cli, "try_adb_fallback", return_value=True) as fallback, mock.patch.object(cli, "emit", return_value=0):
                for command in (["key", "home"], ["text", "--stdin"], ["launch", "settings"]):
                    args = cli.build_parser().parse_args(command)
                    if args.command == "text":
                        args.text = "hello"
                    with self.assertRaises(fb.BackendError) as err:
                        getattr(cli, "cmd_" + args.command)(args, store)
                    self.assertEqual(err.exception.code, "not_paired")
                fallback.assert_not_called()

            with mock.patch.object(cli, "verify_adb_destination", return_value="SERIAL123"), mock.patch.object(cli, "emit", return_value=0):
                cli.cmd_set_adb(cli.build_parser().parse_args(["set-adb", "--enable"]), store)
            saved_dev = store.load()["devices"][0]
            self.assertTrue(saved_dev["adbEnabled"])
            self.assertEqual(saved_dev["adbSerial"], "SERIAL123")
            self.assertFalse(bool(saved_dev.get("tlsFingerprint")))

            with mock.patch.object(cli, "try_adb_fallback", return_value=True) as fallback, mock.patch.object(cli, "emit", return_value=0) as emit:
                for command in (["key", "home"], ["text", "--stdin"], ["launch", "settings"]):
                    args = cli.build_parser().parse_args(command)
                    if args.command == "text":
                        args.text = "hello"
                    getattr(cli, "cmd_" + args.command)(args, store)
                    self.assertEqual(emit.call_args.args[0]["transport"], "adb")
                    self.assertEqual(fallback.call_args.kwargs["expected_serial"], "SERIAL123")
                self.assertEqual(fallback.call_count, 3)

            with mock.patch.object(cli, "emit", return_value=0):
                cli.cmd_set_adb(cli.build_parser().parse_args(["set-adb", "--disable"]), store)
            self.assertFalse(store.load()["devices"][0]["adbEnabled"])
            self.assertEqual(store.load()["devices"][0]["adbSerial"], "")

    def test_discovered_then_manual_ports_survive_rediscovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = fb.ConfigStore(Path(tmp))
            data = store.load()
            device = store.upsert_device(data, {"host": "10.0.0.1", "source": "ssdp", "port": 8080})
            store.upsert_device(data, {"host": "10.0.0.1", "source": "manual", "port": 8888, "dialPort": 9999})
            store.upsert_device(data, {"host": "10.0.0.1", "source": "ssdp", "port": 8080, "dialPort": 8009})
            self.assertEqual((device["port"], device["dialPort"]), (8888, 9999))

    def test_voice_fingerprint_mismatch_before_handshake(self):
        tls = mock.Mock()
        tls.getpeercert.return_value = b"untrusted certificate"
        ctx = mock.Mock()
        ctx.wrap_socket.return_value = tls
        with mock.patch.object(fb.socket, "create_connection"), mock.patch.object(fb, "_unverified_ssl_context", return_value=ctx):
            ws = fb.PureWebSocketClient("10.0.0.1", fingerprint="0" * 64)
            with self.assertRaises(fb.BackendError) as error:
                ws.connect()
        self.assertEqual(error.exception.code, "identity_mismatch")
        tls.sendall.assert_not_called()

    def test_fallback_not_allowed_for_ambiguous_or_identity_failure(self):
        import importlib.machinery
        import importlib.util
        loader = importlib.machinery.SourceFileLoader("cli_fallback_test", str(ROOT / "bin/omamazon-tv"))
        cli = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(cli)
        for code in ("outcome_unknown", "identity_untrusted", "identity_mismatch", "redirect_rejected"):
            self.assertFalse(cli.can_fallback(fb.BackendError(code, "error")))
        self.assertTrue(cli.can_fallback(fb.BackendError("connect_failed", "error")))
        self.assertTrue(cli.can_fallback(fb.BackendError("not_paired", "error")))

    def test_voice_failure_paths_and_completion(self):
        client = mock.Mock(host="10.0.0.1", voice_fingerprint="a" * 64)
        recorder = mock.Mock()
        recorder.stdout.fileno.return_value = 42
        for failure in ("handshake", "spawn", "eof", "send", "stop", "success", "cancel"):
            with self.subTest(failure=failure):
                client.reset_mock(side_effect=True)
                ws = mock.Mock()
                if failure == "handshake":
                    ws.connect.side_effect = fb.BackendError("handshake", "bad")
                if failure == "send":
                    ws.send_binary.side_effect = OSError("send failed")
                if failure == "stop":
                    client.voice_command.side_effect = lambda command: (_ for _ in ()).throw(fb.BackendError("stop_failed", "bad")) if command == "stop" else None
                events = []
                choices = [[42], [0]] if failure not in ("cancel", "eof") else ([[0]] if failure == "cancel" else [[42]])
                reads = [b"audio", b"stop"] if failure not in ("cancel", "eof") else ([b"stop"] if failure == "cancel" else [b""])
                popen = mock.Mock(side_effect=OSError("spawn failed")) if failure == "spawn" else mock.Mock(return_value=recorder)
                with mock.patch.object(fb, "_pick_audio_recorder", return_value=["recorder"]), mock.patch.object(fb, "PureWebSocketClient", return_value=ws), mock.patch.object(fb.subprocess, "Popen", popen), mock.patch.object(fb.sys.stdin, "fileno", return_value=0), mock.patch.object(fb.select, "select", side_effect=[(x, [], []) for x in choices]), mock.patch.object(fb.os, "read", side_effect=reads):
                    if failure in ("success", "cancel"):
                        fb.stream_voice_session(client, events.append)
                        self.assertEqual(events[-1]["state"], "stopped" if failure == "success" else "cancelled")
                        self.assertEqual(client.voice_command.call_args.args[0], "stop")
                    else:
                        with self.assertRaises(Exception):
                            fb.stream_voice_session(client, events.append)
                        self.assertFalse(any(e.get("state") == "stopped" for e in events))

    def test_trust_requires_matching_explicit_fingerprint_and_rejects_change(self):
        import importlib.machinery
        import importlib.util
        loader = importlib.machinery.SourceFileLoader("cli_trust_test", str(ROOT / "bin/omamazon-tv"))
        cli = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(cli)
        with tempfile.TemporaryDirectory() as tmp:
            store = fb.ConfigStore(Path(tmp))
            data = store.load()
            store.upsert_device(data, {"host": "10.0.0.1"})
            store.save(data)
            args = cli.build_parser().parse_args(["trust-device", "--sha256", "a" * 64])
            with mock.patch.object(cli, "observe_fingerprint", return_value="b" * 64), mock.patch.object(cli, "emit"):
                with self.assertRaises(fb.BackendError) as error:
                    cli.cmd_trust_device(args, store)
                self.assertEqual(error.exception.code, "identity_mismatch")
                self.assertNotIn("tlsFingerprint", store.load()["devices"][0])
            with mock.patch.object(cli, "observe_fingerprint", return_value="a" * 64), mock.patch.object(cli, "emit") as emit_mock:
                cli.cmd_trust_device(args, store)
                self.assertEqual(store.load()["devices"][0]["tlsFingerprint"], "a" * 64)
                self.assertFalse(emit_mock.call_args.args[0]["activeDevice"]["adbEnabled"])
                self.assertTrue(emit_mock.call_args.args[0]["activeDevice"]["restTrusted"])
                args.sha256 = "b" * 64
                with self.assertRaises(fb.BackendError):
                    cli.cmd_trust_device(args, store)

            fp_args = cli.build_parser().parse_args(["fingerprint"])
            with mock.patch.object(cli, "observe_fingerprint", side_effect=["a" * 64, "c" * 64]), mock.patch.object(cli, "emit") as fp_emit:
                cli.cmd_fingerprint(fp_args, store)
                fp_payload = fp_emit.call_args.args[0]
                self.assertEqual(fp_payload["sha256"], "a" * 64)
                self.assertEqual(fp_payload["voiceSha256"], "c" * 64)



    def test_ambiguous_voice_start_attempts_stop_and_preserves_result(self):
        for code in ("outcome_unknown", "response_too_large", "http_error"):
            for stop_fails in (False, True):
                with self.subTest(code=code, stop_fails=stop_fails):
                    client = mock.Mock(host="10.0.0.1", voice_fingerprint="a" * 64)
                    def command(action):
                        if action == "start":
                            raise fb.BackendError(code, "Start outcome uncertain.")
                        if stop_fails:
                            raise fb.BackendError("outcome_unknown", "Stop outcome uncertain.")
                    client.voice_command.side_effect = command
                    events = []
                    with mock.patch.object(fb, "_pick_audio_recorder", return_value=["recorder"]), mock.patch.object(fb, "PureWebSocketClient") as ws:
                        with self.assertRaises(fb.BackendError) as error:
                            fb.stream_voice_session(client, events.append)
                    self.assertEqual(error.exception.code, code)
                    self.assertIn("Start outcome uncertain", error.exception.message)
                    self.assertIn("cleanup also failed" if stop_fails else "best-effort stop", error.exception.message)
                    self.assertEqual(client.voice_command.call_args_list, [mock.call("start"), mock.call("stop")])
                    ws.return_value.connect.assert_not_called()
                    self.assertEqual(events, [])

    def test_oversized_voice_start_response_runs_authenticated_cleanup(self):
        for stop_fails in (False, True):
            with self.subTest(stop_fails=stop_fails):
                client = fb.FireTVRestClient("10.0.0.1", client_token="secret", fingerprint="a" * 64)
                start_conn, stop_conn = mock.Mock(), mock.Mock()
                start_conn.getresponse.return_value.read.return_value = b"x" * (fb.MAX_RESPONSE_BYTES + 1)
                if stop_fails:
                    stop_conn.connect.side_effect = OSError("offline")
                else:
                    stop_conn.getresponse.return_value.status = 200
                    stop_conn.getresponse.return_value.read.return_value = b"{}"
                with mock.patch.object(fb, "_pick_audio_recorder", return_value=["recorder"]), mock.patch.object(fb, "PureWebSocketClient") as ws, mock.patch.object(fb.http.client, "HTTPSConnection", side_effect=[start_conn, stop_conn]), mock.patch.object(fb, "verify_peer_fingerprint") as verify:
                    with self.assertRaises(fb.BackendError) as error:
                        fb.stream_voice_session(client, lambda event: self.fail("unexpected voice event"))
                self.assertEqual(error.exception.code, "response_too_large")
                self.assertIn("cleanup also failed" if stop_fails else "best-effort stop", error.exception.message)
                self.assertEqual(start_conn.request.call_args.args[1], "/v1/FireTV/voiceCommand?action=start")
                if not stop_fails:
                    self.assertEqual(stop_conn.request.call_args.args[1], "/v1/FireTV/voiceCommand?action=stop")
                    self.assertEqual(stop_conn.request.call_args.kwargs["headers"]["X-Client-Token"], "secret")
                    self.assertEqual(verify.call_count, 2)
                ws.return_value.connect.assert_not_called()

    def test_public_device_exposes_trust_status_without_secrets(self):
        result = fb.ConfigStore.public_device({"host": "10.0.0.1", "clientToken": "secret", "tlsFingerprint": "a" * 64})
        self.assertTrue(result["paired"])
        self.assertTrue(result["restTrusted"])
        self.assertFalse(result["voiceTrusted"])
        self.assertNotIn("clientToken", result)
        self.assertNotIn("tlsFingerprint", result)
        old_device = fb.ConfigStore.public_device({"host": "10.0.0.2", "clientToken": "existing"})
        self.assertTrue(old_device["paired"])
        self.assertFalse(old_device["restTrusted"])

    @unittest.skipUnless(__import__("shutil").which("node"), "node unavailable")
    def test_queue_drains_accepted_callbacks_after_saturation(self):
        script = r"""
const fs = require('fs');
const path = require('path');
const src = fs.readFileSync(process.argv[1], 'utf8');
const catalog = JSON.parse(fs.readFileSync(path.join(path.dirname(process.argv[1]), 'i18n', 'en.json'), 'utf8'));
const strings = { t: k => (typeof catalog[k] === 'string' ? catalog[k] : k), tn: (k, n) => (catalog[k] ? (n === 1 ? catalog[k].one : catalog[k].other) : k) };
const Commons = { I18n: { formatNumber: n => String(n) } };
const cmdProc = {running: false, command: []};
const cmdOut = {text: '{"ok":true}'};
const Qt = {callLater: fn => fn()};
const root = {commandQueue: [], _activeJob: null, backendBin: '/backend', busy: false,
  errorMessage: '', lastCommandLabel: '', pairingPromptOpen: false, volumeSupported: true,
  sanitizeMarkup: v => String(v || '')};
function getFunction(name, end) {
  let part = src.slice(src.indexOf('  function ' + name + '('), src.indexOf(end)).trim();
  part = part.split('  property var _activeJob')[0].trim();
  return new Function('root', 'cmdProc', 'strings', 'Commons', 'with (root) { return (' + part + ') }')(root, cmdProc, strings, Commons);
}
root._enqueue = getFunction('_enqueue', '  function _drainQueue(');
root._drainQueue = getFunction('_drainQueue', '  Process {\n    id: cmdProc');
let exitText = src.slice(src.indexOf('    onExited: function(exitCode) {', src.indexOf('    id: cmdProc')),
  src.indexOf('\n  }\n\n  Component.onCompleted'));
exitText = exitText.replace('onExited: ', '').trim();
const exited = new Function('root', 'cmdOut', 'Qt', 'strings', 'Commons', 'sanitizeMarkup', 'return (' + exitText + ')')(root, cmdOut, Qt, strings, Commons, root.sanitizeMarkup);
const calls = [];
for (let i = 0; i < 26; i++) root._enqueue(['key', String(i)], 'key', ok => calls.push([i, ok]));
if (root.commandQueue.length !== 24 || calls.length !== 1 || calls[0][0] !== 25 || calls[0][1]) throw Error('saturation');
for (let i = 0; i < 25; i++) {
  if (!cmdProc.running || cmdProc.command[2] !== String(i)) throw Error('wrong drain order ' + i);
  cmdProc.running = false;
  exited(0);
}
if (root.commandQueue.length || root.busy || calls.length !== 26) throw Error('did not finish');
for (let i = 0; i < 25; i++) if (calls[i + 1][0] !== i || !calls[i + 1][1]) throw Error('callback ' + i);
"""
        result = subprocess.run(["node", "-e", script, str(ROOT / "RemoteClient.qml")], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_ssdp_restricts_to_responder_and_rejects_redirects(self):
        self.assertEqual(fb._fetch_dial_description("http://10.0.0.99:60000/dd.xml", expected_host="10.0.0.3"), {})

        class RedirectHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(307)
                self.send_header("Location", "http://127.0.0.1:1/secret")
                self.end_headers()

            def log_message(self, fmt, *args):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), RedirectHandler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            port = srv.server_address[1]
            self.assertEqual(fb._fetch_dial_description(f"http://127.0.0.1:{port}/dd.xml", expected_host="127.0.0.1"), {})
        finally:
            srv.shutdown()
            srv.server_close()

        fake_sock = mock.Mock()
        fake_sock.recvfrom.side_effect = [
            (b"HTTP/1.1 200 OK\r\nLOCATION: http://10.0.0.99:60000/dd.xml\r\n\r\n", ("10.0.0.3", 1900)),
            socket.timeout(),
        ]
        with mock.patch.object(fb.socket, "socket", return_value=fake_sock), mock.patch.object(fb, "_fetch_dial_description", return_value={}) as fetch:
            fb._discover_ssdp(timeout=0.1)
            fetch.assert_called_once_with("http://10.0.0.99:60000/dd.xml", expected_host="10.0.0.3")

    def test_adb_destination_verification_rejects_unauthorized_or_serial_mismatch(self):
        with mock.patch.object(fb, "_adb_binary", return_value="adb"):
            with mock.patch.object(
                fb.subprocess,
                "run",
                side_effect=[
                    subprocess.CompletedProcess([], 0, stdout="connected"),
                    subprocess.CompletedProcess([], 0, stdout="unauthorized\n"),
                ],
            ):
                with self.assertRaises(fb.BackendError) as err:
                    fb.verify_adb_destination("10.0.0.3", 5555)
                self.assertEqual(err.exception.code, "adb_unauthorized")

            with mock.patch.object(
                fb.subprocess,
                "run",
                side_effect=[
                    subprocess.CompletedProcess([], 0, stdout="connected"),
                    subprocess.CompletedProcess([], 0, stdout="device\n"),
                    subprocess.CompletedProcess([], 0, stdout="OTHER_SERIAL\n"),
                ],
            ) as run_mock:
                self.assertFalse(fb.try_adb_fallback("10.0.0.3", 5555, action_name="home", expected_serial="EXPECTED_SERIAL"))
                self.assertEqual(run_mock.call_count, 3)

    def test_config_store_locking_fresh_tempfiles_and_dir_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            state_dir = base / "state"
            store = fb.ConfigStore(state_dir)
            store.save(store._default_data())

            # Failure to secure credential directory must raise an error, not pass silently.
            with mock.patch.object(fb.os, "chmod", side_effect=OSError("chmod denied")):
                with self.assertRaises(fb.BackendError) as err:
                    store.save(store._default_data())
                self.assertEqual(err.exception.code, "state_dir_insecure")

            # Symlinked state_dir must fail closed.
            symlink_dir = base / "sym"
            symlink_dir.symlink_to(state_dir)
            with self.assertRaises(fb.BackendError) as sym_err:
                fb.ConfigStore(symlink_dir).save(store._default_data())
            self.assertEqual(sym_err.exception.code, "state_dir_insecure")

            # Fixed .tmp pathname must not be used (pre-existing config.tmp untouched).
            fixed_tmp = state_dir / "config.tmp"
            fixed_tmp.write_text("do-not-touch", encoding="utf-8")
            store.save(store._default_data())
            self.assertEqual(fixed_tmp.read_text(encoding="utf-8"), "do-not-touch")
            self.assertEqual(os.stat(store.config_path).st_mode & 0o777, 0o600)

            # Concurrent read-modify-write transactions must not drop updates.
            def worker(idx: int) -> None:
                def _mutate(data: dict) -> None:
                    store.upsert_device(data, {"host": f"10.0.0.{idx + 10}", "name": f"TV {idx}"})
                store.transaction(_mutate)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(12)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(len(store.load()["devices"]), 12)

    @unittest.skipUnless(__import__("shutil").which("node"), "node unavailable")
    def test_queue_rejection_calls_discovery_and_apps_callbacks(self):
        script = r"""
const fs = require('fs');
const path = require('path');
const src = fs.readFileSync(process.argv[1], 'utf8');
const catalog = JSON.parse(fs.readFileSync(path.join(path.dirname(process.argv[1]), 'i18n', 'en.json'), 'utf8'));
const strings = { t: k => (typeof catalog[k] === 'string' ? catalog[k] : k), tn: (k, n) => (catalog[k] ? (n === 1 ? catalog[k].one : catalog[k].other) : k) };
const Commons = { I18n: { formatNumber: n => String(n) } };
const root = { commandQueue: Array(24).fill({}), discovering: false, loadingApps: false,
  errorMessage: '', statusMessage: '', _drainQueue: () => {} };
function install(name, next) {
  let part = src.slice(src.indexOf('  function ' + name + '('), src.indexOf('  function ' + next + '(')).trim();
  part = part.split('  property var _activeJob')[0].trim();
  root[name] = new Function('root', 'strings', 'Commons', 'with (root) { return (' + part + ') }')(root, strings, Commons);
}
install('_enqueue', '_drainQueue');
install('discoverDevices', 'addDevice');
install('fetchApps', 'launchApp');
root.discoverDevices();
if (root.discovering || root.commandQueue.length !== 24 || !root.errorMessage.includes('full')) throw Error('discovery rejection');
root.fetchApps();
if (root.loadingApps || root.commandQueue.length !== 24) throw Error('apps rejection');
"""
        result = subprocess.run(["node", "-e", script, str(ROOT / "RemoteClient.qml")], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_ssdp_restricts_to_responder_and_rejects_redirects(self):
        self.assertEqual(fb._fetch_dial_description("http://10.0.0.99:60000/dd.xml", expected_host="10.0.0.3"), {})

        class RedirectHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(307)
                self.send_header("Location", "http://127.0.0.1:1/secret")
                self.end_headers()

            def log_message(self, fmt, *args):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), RedirectHandler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            port = srv.server_address[1]
            self.assertEqual(fb._fetch_dial_description(f"http://127.0.0.1:{port}/dd.xml", expected_host="127.0.0.1"), {})
        finally:
            srv.shutdown()
            srv.server_close()

        fake_sock = mock.Mock()
        fake_sock.recvfrom.side_effect = [
            (b"HTTP/1.1 200 OK\r\nLOCATION: http://10.0.0.99:60000/dd.xml\r\n\r\n", ("10.0.0.3", 1900)),
            socket.timeout(),
        ]
        with mock.patch.object(fb.socket, "socket", return_value=fake_sock), mock.patch.object(fb, "_fetch_dial_description", return_value={}) as fetch:
            fb._discover_ssdp(timeout=0.1)
            fetch.assert_called_once_with("http://10.0.0.99:60000/dd.xml", expected_host="10.0.0.3")

    def test_adb_destination_verification_rejects_unauthorized_or_serial_mismatch(self):
        with mock.patch.object(fb, "_adb_binary", return_value="adb"):
            with mock.patch.object(
                fb.subprocess,
                "run",
                side_effect=[
                    subprocess.CompletedProcess([], 0, stdout="connected"),
                    subprocess.CompletedProcess([], 0, stdout="unauthorized\n"),
                ],
            ):
                with self.assertRaises(fb.BackendError) as err:
                    fb.verify_adb_destination("10.0.0.3", 5555)
                self.assertEqual(err.exception.code, "adb_unauthorized")

            with mock.patch.object(
                fb.subprocess,
                "run",
                side_effect=[
                    subprocess.CompletedProcess([], 0, stdout="connected"),
                    subprocess.CompletedProcess([], 0, stdout="device\n"),
                    subprocess.CompletedProcess([], 0, stdout="OTHER_SERIAL\n"),
                ],
            ) as run_mock:
                self.assertFalse(fb.try_adb_fallback("10.0.0.3", 5555, action_name="home", expected_serial="EXPECTED_SERIAL"))
                self.assertEqual(run_mock.call_count, 3)

    def test_config_store_locking_fresh_tempfiles_and_dir_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            state_dir = base / "state"
            store = fb.ConfigStore(state_dir)
            store.save(store._default_data())

            # Failure to secure credential directory must raise an error, not pass silently.
            with mock.patch.object(fb.os, "chmod", side_effect=OSError("chmod denied")):
                with self.assertRaises(fb.BackendError) as err:
                    store.save(store._default_data())
                self.assertEqual(err.exception.code, "state_dir_insecure")

            # Symlinked state_dir must fail closed.
            symlink_dir = base / "sym"
            symlink_dir.symlink_to(state_dir)
            with self.assertRaises(fb.BackendError) as sym_err:
                fb.ConfigStore(symlink_dir).save(store._default_data())
            self.assertEqual(sym_err.exception.code, "state_dir_insecure")

            # Fixed .tmp pathname must not be used (pre-existing config.tmp untouched).
            fixed_tmp = state_dir / "config.tmp"
            fixed_tmp.write_text("do-not-touch", encoding="utf-8")
            store.save(store._default_data())
            self.assertEqual(fixed_tmp.read_text(encoding="utf-8"), "do-not-touch")
            self.assertEqual(os.stat(store.config_path).st_mode & 0o777, 0o600)

            # Concurrent read-modify-write transactions must not drop updates.
            def worker(idx: int) -> None:
                def _mutate(data: dict) -> None:
                    store.upsert_device(data, {"host": f"10.0.0.{idx + 10}", "name": f"TV {idx}"})
                store.transaction(_mutate)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(12)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(len(store.load()["devices"]), 12)


if __name__ == "__main__":
    unittest.main()
