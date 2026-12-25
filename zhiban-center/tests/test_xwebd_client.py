"""Offline unit tests for xwebd client safety, parsing, and redaction.

NOTE: All token/key strings below are synthetic test fixtures (dummy_*),
NOT real secrets.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.config import mask_secret, redact, redact_text
from core.xwebd_client import (
    CommandSafetyError,
    NC_FIXED_COMMAND,
    build_http_request,
    parse_http_response,
    validate_api_route,
    validate_shell_command,
)


class SafetyTests(unittest.TestCase):
    def test_blocks_double_quotes_and_dangerous_words(self):
        dangerous = [
            'grep -iE "oom|killed" /tmp/log',
            "dmesg | grep reboot",
            "ps w",
            "wget -qO- http://127.0.0.1:8080/api/ping; reboot",
            "cat /tmp/a && poweroff",
            "echo `reboot`",
            "rm -f /tmp/x",
            "cat /tmp/x > /tmp/y",
            "kill 123",
        ]
        for cmd in dangerous:
            with self.subTest(cmd=cmd):
                with self.assertRaises(CommandSafetyError):
                    validate_shell_command(cmd)

    def test_accepts_safe_whitelisted_prefix(self):
        cmd = "wget -qO- http://127.0.0.1:8080/api/system"
        self.assertEqual(validate_shell_command(cmd), cmd)

    def test_api_route_whitelist(self):
        self.assertEqual(validate_api_route("GET", "/api/ping"), ("GET", "/api/ping"))
        self.assertEqual(validate_api_route("GET", "/api/logs?lines=30"), ("GET", "/api/logs?lines=30"))
        with self.assertRaises(CommandSafetyError):
            validate_api_route("POST", "/api/self-update")
        with self.assertRaises(CommandSafetyError):
            validate_api_route("GET", "/api/assistant/deploy")
        with self.assertRaises(CommandSafetyError):
            validate_api_route("GET", "/api/ping?x=1;reboot")


class HttpParsingTests(unittest.TestCase):
    def test_parse_pty_echo_and_crlf(self):
        raw = (
            b"GET /api/ping HTTP/1.0\r\r\nHost: 127.0.0.1:8080\r\r\n\r\r\n"
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
            b"Content-Length: 11\r\nConnection: close\r\n\r\n{\"ok\":true}"
        )
        resp = parse_http_response(raw)
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.payload, {"ok": True})
        self.assertEqual(resp.headers["connection"], "close")

    def test_parse_pty_crcrlf_response(self):
        raw = (
            b"HTTP/1.1 200 OK\r\r\r\nContent-Type: application/json\r\r\r\n"
            b"Content-Length: 11\r\r\r\nConnection: close\r\r\r\n\r\r\r\n{\"ok\":true}"
        )
        resp = parse_http_response(raw)
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.payload, {"ok": True})

    def test_parse_lf_only_response(self):
        resp = parse_http_response(b"HTTP/1.0 404 Not Found\n\n{\"ok\":false}")
        self.assertEqual(resp.status, 404)
        self.assertFalse(resp.payload["ok"])

    def test_parse_rejects_garbage(self):
        with self.assertRaises(ValueError):
            parse_http_response(b"random pty echo")

    def test_build_http_request_compact(self):
        req = build_http_request("POST", "/api/assistant/wakeup", {})
        self.assertTrue(req.startswith(b"POST /api/assistant/wakeup HTTP/1.0\r\n"))
        self.assertIn(b"Content-Length: 2\r\n", req)
        self.assertTrue(req.endswith(b"\r\n\r\n{}"))
        put = build_http_request("PUT", "/api/assistant/config", {"volume": 20})
        self.assertIn(b'{"volume":20}', put)
        self.assertNotIn(b'"volume": 20', put)

    def test_nc_fixed_command_has_no_quotes(self):
        self.assertNotIn('"', NC_FIXED_COMMAND)
        self.assertNotIn("|", NC_FIXED_COMMAND)


class RedactionTests(unittest.TestCase):
    def test_redact_nested_dict(self):
        data = {
            "ws_token": "dummy_token_0000_placeholder_1234",
            "nested": {"agent_key": "dummy_key_0000_placeholder_5678", "volume": 20},
            "list": [{"token": "dummy_secret_0000_placeholder_9012"}],
        }
        clean = redact(data)
        self.assertNotIn("dummy_token_0000_placeholder_1234", str(clean))
        self.assertNotIn("dummy_key_0000_placeholder_5678", str(clean))
        self.assertNotIn("dummy_secret_0000_placeholder_9012", str(clean))
        self.assertEqual(clean["nested"]["volume"], 20)
        self.assertTrue(clean["ws_token"].startswith("dumm"))
        self.assertTrue(clean["ws_token"].endswith("1234"))

    def test_redact_text(self):
        text = '{"ws_token": "dummy_token_1111_placeholder_2222"} ws_token=dummy_token_3333_placeholder_4444'
        clean = redact_text(text)
        self.assertNotIn("dummy_token_1111_placeholder_2222", clean)
        self.assertNotIn("dummy_token_3333_placeholder_4444", clean)
        self.assertEqual(mask_secret(""), "")


if __name__ == "__main__":
    unittest.main()
