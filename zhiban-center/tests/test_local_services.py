"""Offline unit tests for local services, IP mismatch detection, and config repair.

NOTE: All IP addresses, keys, and passwords below are synthetic test fixtures
(RFC 5737 documentation IPs and dummy_* placeholders), NOT real secrets.
"""

from __future__ import annotations

import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import local_services as ls


class MockHandler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = json.dumps({"ok": True, "media_host": "192.0.2.10", "agent": {"online": True}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


class LocalServicesTests(unittest.TestCase):
    def test_detect_network_mismatch(self):
        status = {
            "media_host": "198.51.100.10",
            "robot_source_ip": "198.51.100.20",
            "agent": {"online": False, "last_seen_seconds": 301559.7},
        }
        result = ls.detect_network_mismatch(status, "192.0.2.20", "192.0.2.10")
        self.assertTrue(result["mismatch"])
        self.assertEqual(len(result["reasons"]), 3)
        self.assertEqual(result["expected_media_host"], "192.0.2.10")
        self.assertEqual(result["expected_robot_source_ip"], "192.0.2.20")

    def test_detect_network_match(self):
        status = {
            "media_host": "192.0.2.10",
            "robot_source_ip": "192.0.2.20",
            "agent": {"online": True, "last_seen_seconds": 1.2},
        }
        result = ls.detect_network_mismatch(status, "192.0.2.20", "192.0.2.10")
        self.assertFalse(result["mismatch"])
        self.assertEqual(result["reasons"], [])

    def test_atomic_config_update_and_backup_preserves_other_fields(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.json"
            original = {
                "media_host": "198.51.100.10",
                "robot_source_ip": "198.51.100.20",
                "adb_path": "/path/to/platform-tools/adb",
                "agent_key": "dummy_key_0000_placeholder_5678",
                "navidrome_password": "dummy_password_1234",
            }
            cfg.write_text(json.dumps(original, ensure_ascii=False, indent=4), encoding="utf-8")
            result = ls.atomic_update_music_config(
                {"media_host": "192.0.2.10", "robot_source_ip": "192.0.2.20"},
                config_path=cfg,
            )
            backup = Path(result["backup"])
            self.assertTrue(backup.is_file())
            updated = json.loads(cfg.read_text(encoding="utf-8"))
            self.assertEqual(updated["media_host"], "192.0.2.10")
            self.assertEqual(updated["robot_source_ip"], "192.0.2.20")
            self.assertEqual(updated["adb_path"], "/path/to/platform-tools/adb")
            self.assertEqual(updated["agent_key"], original["agent_key"])
            self.assertEqual(updated["navidrome_password"], original["navidrome_password"])
            self.assertEqual(json.loads(backup.read_text(encoding="utf-8")), original)
            self.assertNotIn("dummy_password_1234", str(result["config"]))
            with self.assertRaises(ValueError):
                ls.atomic_update_music_config({"ssh_host": "evil"}, config_path=cfg)

    def test_http_json_mock_server(self):
        server = HTTPServer(("127.0.0.1", 0), MockHandler)
        port = server.server_address[1]
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        try:
            data = ls.http_json(f"http://127.0.0.1:{port}/api/status", timeout=2)
            self.assertTrue(data["ok"])
            self.assertEqual(data["media_host"], "192.0.2.10")
        finally:
            server.shutdown()
            server.server_close()
            th.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
