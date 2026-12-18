import http.client
import json
import socket
import threading
import unittest
from unittest.mock import patch

import app


class HttpSecurityHandlerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = app.SingleInstanceHTTPServer(('127.0.0.1', 0), app.Handler)
        cls.port = cls.server.server_port
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _raw_request(self, raw_bytes: bytes):
        with socket.create_connection(('127.0.0.1', self.port), timeout=5) as sock:
            sock.sendall(raw_bytes)
            chunks = []
            while True:
                part = sock.recv(4096)
                if not part:
                    break
                chunks.append(part)
        raw = b''.join(chunks)
        head, _, body = raw.partition(b'\r\n\r\n')
        status_line = head.split(b'\r\n', 1)[0].decode('latin-1')
        status = int(status_line.split()[1])
        return status, head.decode('latin-1'), body

    def _post(self, path: str, body: bytes, headers: dict | None = None):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        try:
            hdrs = {'Content-Type': 'application/json', 'Host': f'127.0.0.1:{self.port}'}
            if headers:
                hdrs.update(headers)
            conn.request('POST', path, body=body, headers=hdrs)
            resp = conn.getresponse()
            data = resp.read()
            return resp.status, dict(resp.getheaders()), data
        finally:
            conn.close()

    def test_f01_rejects_negative_invalid_missing_oversized_and_conflicting_content_length(self):
        with patch.object(app, 'analyse', side_effect=AssertionError('must not invoke engine')):
            # Negative Content-Length
            st, _, _ = self._raw_request(
                f'POST /api/pgn HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n'
                f'Content-Length: -1\r\nConnection: close\r\n\r\n{{"pgn":"1. e4 *"}}'.encode()
            )
            self.assertEqual(st, 400)

            # Non-numeric Content-Length
            st, _, _ = self._raw_request(
                f'POST /api/pgn HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n'
                f'Content-Length: abc\r\nConnection: close\r\n\r\n'.encode()
            )
            self.assertEqual(st, 400)

            # Missing Content-Length
            st, _, _ = self._raw_request(
                f'POST /api/pgn HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n'
                f'Connection: close\r\n\r\n'.encode()
            )
            self.assertEqual(st, 411)

            # Zero Content-Length / empty body
            st, _, _ = self._raw_request(
                f'POST /api/pgn HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n'
                f'Content-Length: 0\r\nConnection: close\r\n\r\n'.encode()
            )
            self.assertEqual(st, 400)

            # Oversized (> 2 MB)
            st, _, _ = self._raw_request(
                f'POST /api/pgn HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n'
                f'Content-Length: 2000001\r\nConnection: close\r\n\r\n'.encode()
            )
            self.assertEqual(st, 413)

            # Conflicting duplicate Content-Length
            st, _, _ = self._raw_request(
                f'POST /api/pgn HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n'
                f'Content-Length: 10\r\nContent-Length: 15\r\nConnection: close\r\n\r\n'.encode()
            )
            self.assertEqual(st, 400)

            # Unsupported Transfer-Encoding: chunked
            st, _, _ = self._raw_request(
                f'POST /api/pgn HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n'
                f'Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n0\r\n\r\n'.encode()
            )
            self.assertEqual(st, 400)

    def test_f01_rejects_malformed_json_and_non_object_json_types(self):
        for payload in (b'{invalid', b'\xff\xfe', b'[]', b'null', b'"hello"', b'123', b'true'):
            with self.subTest(payload=payload):
                st, _, body = self._post('/api/pgn', payload)
                self.assertEqual(st, 400)
                self.assertIn('error', json.loads(body))

    def test_f02_dns_rebinding_host_origin_and_sec_fetch_site_protection(self):
        # Valid localhost and loopback Hosts work on GET and POST
        for valid_host in (f'127.0.0.1:{self.port}', f'localhost:{self.port}', f'[::1]:{self.port}'):
            st, head, _ = self._raw_request(
                f'GET /api/status HTTP/1.1\r\nHost: {valid_host}\r\nConnection: close\r\n\r\n'.encode()
            )
            self.assertEqual(st, 200)
            self.assertNotIn('Access-Control-Allow-Origin', head)

        # Invalid Hosts rejected with 403 on both GET and POST
        for bad_host in ('evil.example:8765', f'evil.example:{self.port}', '127.0.0.1:9999', f'localhost.evil.com:{self.port}'):
            with self.subTest(bad_host=bad_host):
                st_get, _, _ = self._raw_request(
                    f'GET /api/status HTTP/1.1\r\nHost: {bad_host}\r\nConnection: close\r\n\r\n'.encode()
                )
                self.assertEqual(st_get, 403)
                body = b'{"pgn":"1. e4 *"}'
                st_post, _, _ = self._raw_request(
                    f'POST /api/pgn HTTP/1.1\r\nHost: {bad_host}\r\n'
                    f'Content-Length: {len(body)}\r\nConnection: close\r\n\r\n'.encode() + body
                )
                self.assertEqual(st_post, 403)

        # Missing Host on HTTP/1.1 -> 400
        st, _, _ = self._raw_request(b'GET /api/status HTTP/1.1\r\nConnection: close\r\n\r\n')
        self.assertEqual(st, 400)

        # Cross-origin Origin and Sec-Fetch-Site: cross-site rejected on POST
        st, _, _ = self._post('/api/pgn', b'{"pgn":"1. e4 *"}', {'Origin': 'https://evil.example'})
        self.assertEqual(st, 403)
        st, _, _ = self._post('/api/pgn', b'{"pgn":"1. e4 *"}', {'Sec-Fetch-Site': 'cross-site'})
        self.assertEqual(st, 403)

    def test_valid_endpoints_and_static_path_traversal_protection(self):
        # Normal POST /api/pgn & /api/position still work
        st, _, body = self._post('/api/pgn', b'{"pgn":"1. e4 e5 *"}')
        self.assertEqual(st, 200)
        self.assertEqual(len(json.loads(body)['moves']), 2)

        st, _, body = self._post('/api/position', b'{"moves":["e2e4"]}')
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(body)['last_san'], 'e4')

        # Static assets & path traversal check
        st, _, _ = self._raw_request(
            f'GET /pieces/cburnett/wK.svg HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nConnection: close\r\n\r\n'.encode()
        )
        self.assertEqual(st, 200)
        st, _, _ = self._raw_request(
            f'GET /assets/../app.py HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nConnection: close\r\n\r\n'.encode()
        )
        self.assertEqual(st, 404)


class AvatarUrlSecurityTests(unittest.TestCase):
    def test_f03_allows_trusted_chesscom_cdn_avatars(self):
        valid_urls = [
            'https://images.chesscomfiles.com/uploads/v1/user/12345.abcde.200x200o.jpg',
            'https://images.chesscomfiles.com/uploads/v1/master_player/999.webp',
            'https://images.chesscomfiles.com:443/uploads/v1/user/avatar.png',
        ]
        for url in valid_urls:
            with self.subTest(url=url):
                self.assertEqual(app.chesscom_avatar_url(url), url)

        pgn = (
            f'[White "Carlsen"]\n[WhiteAvatar "{valid_urls[0]}"]\n'
            f'[Black "Nakamura"]\n[BlackAvatar "{valid_urls[1]}"]\n\n1. e4 e5 *'
        )
        parsed = app.parse(pgn)
        self.assertEqual(parsed['players']['white']['avatar'], valid_urls[0])
        self.assertEqual(parsed['players']['black']['avatar'], valid_urls[1])

    def test_f03_rejects_untrusted_protocols_external_hosts_local_networks_and_bypasses(self):
        bad_urls = [
            'http://images.chesscomfiles.com/uploads/v1/user/1.jpg',
            'https://evil.example/uploads/v1/user/1.jpg',
            'https://images.chesscomfiles.com.evil.example/uploads/v1/user/1.jpg',
            'https://user:pass@images.chesscomfiles.com/uploads/v1/user/1.jpg',
            'https://images.chesscomfiles.com:8443/uploads/v1/user/1.jpg',
            'https://images.chesscomfiles.com/uploads/v1/user/../../secret.jpg',
            'https://images.chesscomfiles.com/uploads/v1/user/%2e%2e/secret.jpg',
            'https://images.chesscomfiles.com/uploads/v1/user/1.svg',
            'https://images.chesscomfiles.com/uploads/v1/user/1.jpg\\evil',
            'javascript:alert(1)',
            'data:image/png;base64,iVBORw0KGgo=',
            'file:///etc/passwd',
            'http://127.0.0.1:8765/assets/grain.png',
            'https://127.0.0.1/uploads/v1/user/1.jpg',
            'https://192.168.1.10/uploads/v1/user/1.jpg',
            'https://[::1]/uploads/v1/user/1.jpg',
        ]
        for url in bad_urls:
            with self.subTest(url=url):
                self.assertIsNone(app.chesscom_avatar_url(url))
                pgn = f'[White "Test"]\n[WhiteAvatar "{url}"]\n\n1. e4 *'
                parsed = app.parse(pgn)
                self.assertIsNone(parsed['players']['white']['avatar'])


if __name__ == '__main__':
    unittest.main()
