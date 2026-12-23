"""Targeted regression tests for RFC 9110 gzip negotiation, ETags, Vary, and cache eviction."""

from __future__ import annotations

import gzip
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from tunnelome_gui.server import _STATIC_CACHE, create_server


class HttpCachingNegotiationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.server = create_server("127.0.0.1", 0, repo_root=Path(__file__).resolve().parents[1])
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def _get(self, path: str, headers: dict[str, str] | None = None):
        req = urllib.request.Request(self.base + path, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    def test_gzip_qvalue_negotiation(self) -> None:
        # gzip;q=0 must NOT return gzip
        for header_val in ("gzip;q=0", "gzip;q=0.0", "deflate, gzip;q=0", "*;q=0", "gzip;q=invalid"):
            with self.subTest(accept_encoding=header_val):
                status, headers, body = self._get("/", {"Accept-Encoding": header_val})
                self.assertEqual(status, 200)
                self.assertIsNone(headers.get("Content-Encoding"))
                self.assertIn("Accept-Encoding", headers.get("Vary", ""))
                self.assertTrue(headers.get("ETag", "").endswith('-id"'))
                self.assertIn(b"<!doctype html", body.lower())

        # Positive q-value or wildcard must return gzip
        for header_val in ("gzip", "gzip;q=0.5", "br, gzip;q=0.8", "*;q=0.5"):
            with self.subTest(accept_encoding=header_val):
                status, headers, body = self._get("/", {"Accept-Encoding": header_val})
                self.assertEqual(status, 200)
                self.assertEqual(headers.get("Content-Encoding"), "gzip")
                self.assertIn("Accept-Encoding", headers.get("Vary", ""))
                self.assertTrue(headers.get("ETag", "").endswith('-gz"'))
                self.assertIn(b"<!doctype html", gzip.decompress(body).lower())

    def test_representation_specific_etags_and_304_vary(self) -> None:
        # Fetch identity & gzip representations
        s_id, h_id, _ = self._get("/", {"Accept-Encoding": "identity"})
        s_gz, h_gz, _ = self._get("/", {"Accept-Encoding": "gzip"})
        self.assertEqual((s_id, s_gz), (200, 200))
        etag_id = h_id["ETag"]
        etag_gz = h_gz["ETag"]
        self.assertNotEqual(etag_id, etag_gz)
        self.assertIn("Accept-Encoding", h_id.get("Vary", ""))
        self.assertIn("Accept-Encoding", h_gz.get("Vary", ""))

        # Matching If-None-Match returns 304 WITH Vary: Accept-Encoding
        s_304_id, h_304_id, _ = self._get("/", {"Accept-Encoding": "identity", "If-None-Match": etag_id})
        self.assertEqual(s_304_id, 304)
        self.assertEqual(h_304_id.get("ETag"), etag_id)
        self.assertIn("Accept-Encoding", h_304_id.get("Vary", ""))

        s_304_gz, h_304_gz, _ = self._get("/", {"Accept-Encoding": "gzip", "If-None-Match": f'W/{etag_gz}'})
        self.assertEqual(s_304_gz, 304)
        self.assertEqual(h_304_gz.get("ETag"), etag_gz)
        self.assertIn("Accept-Encoding", h_304_gz.get("Vary", ""))

        # Cross-representation ETag must NOT yield 304
        s_miss, h_miss, _ = self._get("/", {"Accept-Encoding": "identity", "If-None-Match": etag_gz})
        self.assertEqual(s_miss, 200)
        self.assertEqual(h_miss.get("ETag"), etag_id)
        self.assertIn("Accept-Encoding", h_miss.get("Vary", ""))

    def test_json_vary_header_on_large_payload(self) -> None:
        s_id, h_id, body_id = self._get("/api/datasets/synthetic", {"Accept-Encoding": "gzip;q=0"})
        s_gz, h_gz, body_gz = self._get("/api/datasets/synthetic", {"Accept-Encoding": "gzip"})
        self.assertEqual((s_id, s_gz), (200, 200))
        self.assertIsNone(h_id.get("Content-Encoding"))
        self.assertEqual(h_gz.get("Content-Encoding"), "gzip")
        self.assertIn("Accept-Encoding", h_id.get("Vary", ""))
        self.assertIn("Accept-Encoding", h_gz.get("Vary", ""))
        self.assertEqual(body_id, gzip.decompress(body_gz))

    def test_static_cache_evicts_obsolete_revisions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            asset = tmp_root / "ephemeral.js"
            asset.write_text("var x = '" + ("a" * 5000) + "';\n", encoding="utf-8")
            # Point handler static_root temporarily to tmp_root
            orig_root = self.server.RequestHandlerClass.static_root
            self.server.RequestHandlerClass.static_root = tmp_root
            try:
                _STATIC_CACHE.clear()
                s1, h1, _ = self._get("/static/ephemeral.js", {"Accept-Encoding": "gzip"})
                self.assertEqual(s1, 200)
                self.assertEqual(len(_STATIC_CACHE), 1)
                etag1 = h1["ETag"]

                # Modify file with a newer mtime and different size
                time.sleep(0.02)
                asset.write_text("var x = '" + ("b" * 5200) + "';\n", encoding="utf-8")
                os.utime(asset, ns=(asset.stat().st_atime_ns, asset.stat().st_mtime_ns + 10_000_000))

                s2, h2, _ = self._get("/static/ephemeral.js", {"Accept-Encoding": "gzip"})
                self.assertEqual(s2, 200)
                self.assertNotEqual(h2["ETag"], etag1)
                # Cache MUST still contain only 1 entry (obsolete revision evicted!)
                self.assertEqual(len(_STATIC_CACHE), 1)
            finally:
                self.server.RequestHandlerClass.static_root = orig_root
                _STATIC_CACHE.clear()


if __name__ == "__main__":
    unittest.main()
