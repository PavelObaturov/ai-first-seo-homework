import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from client import KeysoClient, load_token


class Response:
    def __init__(self, status, payload=None, headers=None, text=""):
        self.status_code = status
        self._payload = payload or {}
        self.headers = headers or {}
        self.text = text

    def json(self):
        return self._payload


class KeyssoClientTests(unittest.TestCase):
    def test_load_token_from_explicit_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text("KEYSSO_TOKEN='demo-token'\n", encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(load_token(path), "demo-token")

    def test_empty_token_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text("KEYSSO_TOKEN=\n", encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True):
                with self.assertRaisesRegex(RuntimeError, "Токен не найден"):
                    load_token(path)

    def test_header_contains_token(self):
        api = KeysoClient(token="secret")
        self.assertEqual(api.session.headers["X-Keyso-TOKEN"], "secret")

    def test_202_polling_then_success(self):
        api = KeysoClient(token="secret")
        api.session.get = Mock(side_effect=[Response(202), Response(200, {"ok": True})])
        with patch("client.time.sleep"):
            self.assertEqual(api.get("/test"), {"ok": True})

    def test_401_does_not_echo_response(self):
        api = KeysoClient(token="secret")
        api.session.get = Mock(return_value=Response(401, text="sensitive"))
        with self.assertRaisesRegex(RuntimeError, "токен не принят") as caught:
            api.get("/test")
        self.assertNotIn("sensitive", str(caught.exception))

    def test_429_honors_retry_after(self):
        api = KeysoClient(token="secret", max_retries=2)
        api.session.get = Mock(side_effect=[
            Response(429, headers={"Retry-After": "1"}), Response(200, {"ok": True})
        ])
        with patch("client.time.sleep") as sleep:
            api.get("/test")
        sleep.assert_called_with(1.0)

    def test_per_page_limit(self):
        api = KeysoClient(token="secret")
        with self.assertRaisesRegex(ValueError, "1 до 500"):
            api.fetch_all("/test", per_page=501)

    def test_pagination_deduplicates_and_limits(self):
        api = KeysoClient(token="secret")
        api.get = Mock(side_effect=[
            {"data": [{"word": "a", "url": "u", "pos": 1}], "last_page": 2},
            {"data": [
                {"word": "a", "url": "u", "pos": 1},
                {"word": "b", "url": "v", "pos": 2},
            ]},
        ])
        rows = api.fetch_all("/test", per_page=100, max_rows=2, progress=False)
        self.assertEqual([row["word"] for row in rows], ["a", "b"])


if __name__ == "__main__":
    unittest.main()
