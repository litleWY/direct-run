import asyncio
import importlib.machinery
import importlib.util
import os
import socket
import struct
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
BIN_PATH = REPO_ROOT / "bin" / "direct-run"


def _load_direct_run():
    loader = importlib.machinery.SourceFileLoader("direct_run_mod", str(BIN_PATH))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


dr = _load_direct_run()


def _build_dns_response(txid: int, qname: str, answers, flags: int = 0x8180) -> bytes:
    """Build a minimal DNS wire-format response for testing _parse_dns_a_records."""
    qbytes = dr._encode_dns_name(qname) + struct.pack("!HH", 1, 1)
    header = struct.pack("!HHHHHH", txid, flags, 1, len(answers), 0, 0)
    ans_bytes = bytearray()
    for rtype, ttl, rdata in answers:
        # Pointer to question name at offset 12 (0xC00C)
        ans_bytes.extend(struct.pack("!HHHIH", 0xC00C, rtype, 1, ttl, len(rdata)))
        ans_bytes.extend(rdata)
    return header + qbytes + bytes(ans_bytes)


class TestDNSWireHelpers(unittest.TestCase):
    def test_encode_dns_name_valid(self):
        encoded = dr._encode_dns_name("api.github.com.")
        self.assertEqual(encoded, b"\x03api\x06github\x03com\x00")

    def test_encode_dns_name_rejects_empty_label(self):
        with self.assertRaises(ValueError):
            dr._encode_dns_name("bad..example.com")

    def test_parse_a_records_filters_fake_ip(self):
        resp = _build_dns_response(
            0x1234,
            "example.com",
            [
                (1, 120, socket.inet_aton("198.18.0.42")),  # Fake-IP -> must reject
                (1, 120, socket.inet_aton("198.19.255.1")),  # Fake-IP (/15) -> must reject
                (5, 60, dr._encode_dns_name("alias.example.com")),  # CNAME -> skip cleanly
                (1, 90, socket.inet_aton("93.184.216.34")),  # Real IP -> keep
            ],
        )
        ips, ttl, truncated = dr._parse_dns_a_records(resp, 0x1234)
        self.assertEqual(ips, ["93.184.216.34"])
        self.assertEqual(ttl, 90)
        self.assertFalse(truncated)

    def test_parse_rejects_txid_mismatch(self):
        resp = _build_dns_response(0x1111, "example.com", [(1, 60, socket.inet_aton("1.1.1.1"))])
        with self.assertRaises(ValueError):
            dr._parse_dns_a_records(resp, 0x2222)

    def test_resolver_refuses_direct_fake_ip_literal(self):
        resolver = dr.DirectDNSResolver(1, ["1.1.1.1"])
        with self.assertRaises(RuntimeError):
            resolver.resolve_sync("198.18.0.2")

    def test_resolver_returns_localhost_without_network(self):
        resolver = dr.DirectDNSResolver(1, ["1.1.1.1"])
        self.assertEqual(resolver.resolve_sync("localhost"), ["127.0.0.1"])
        self.assertEqual(resolver.resolve_sync("127.0.0.1"), ["127.0.0.1"])


class _EchoHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = f"PATH={self.path}".encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):  # noqa: A002
        return


class TestBridgeLocalLoopback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = HTTPServer(("127.0.0.1", 0), _EchoHandler)
        cls.http_port = cls.httpd.server_address[1]
        cls.http_thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.http_thread.start()

        cls.ready = threading.Event()
        cls.holder = {}

        def _run_bridge():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            bridge = dr.DirectBridgeServer("lo0", 1, ["1.1.1.1"], verbose=False)
            port = loop.run_until_complete(bridge.start())
            cls.holder["loop"] = loop
            cls.holder["bridge"] = bridge
            cls.holder["port"] = port
            cls.ready.set()
            loop.run_forever()
            loop.run_until_complete(bridge.stop())
            loop.close()

        cls.bridge_thread = threading.Thread(target=_run_bridge, daemon=True)
        cls.bridge_thread.start()
        assert cls.ready.wait(timeout=5.0)
        cls.bridge_port = cls.holder["port"]

    @classmethod
    def tearDownClass(cls):
        cls.holder["loop"].call_soon_threadsafe(cls.holder["loop"].stop)
        cls.bridge_thread.join(timeout=2.0)
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def test_plain_http_proxy(self):
        with socket.create_connection(("127.0.0.1", self.bridge_port), timeout=5) as s:
            req = (
                f"GET http://127.0.0.1:{self.http_port}/hello?x=1 HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.http_port}\r\n"
                f"Connection: close\r\n\r\n"
            ).encode("ascii")
            s.sendall(req)
            chunks = []
            while True:
                data = s.recv(4096)
                if not data:
                    break
                chunks.append(data)
        resp = b"".join(chunks)
        self.assertIn(b"200 OK", resp)
        self.assertIn(b"PATH=/hello?x=1", resp)

    def test_http_connect_tunnel(self):
        with socket.create_connection(("127.0.0.1", self.bridge_port), timeout=5) as s:
            s.sendall(
                f"CONNECT 127.0.0.1:{self.http_port} HTTP/1.1\r\nHost: 127.0.0.1:{self.http_port}\r\n\r\n".encode(
                    "ascii"
                )
            )
            hdr = b""
            while b"\r\n\r\n" not in hdr:
                hdr += s.recv(4096)
            self.assertIn(b"200 Connection Established", hdr)

            s.sendall(
                f"GET /connect-ok HTTP/1.1\r\nHost: 127.0.0.1:{self.http_port}\r\nConnection: close\r\n\r\n".encode(
                    "ascii"
                )
            )
            chunks = []
            while True:
                data = s.recv(4096)
                if not data:
                    break
                chunks.append(data)
        resp = b"".join(chunks)
        self.assertIn(b"PATH=/connect-ok", resp)

    def test_socks5_tunnel(self):
        with socket.create_connection(("127.0.0.1", self.bridge_port), timeout=5) as s:
            # Greeting: version 5, 1 method, no-auth (0x00)
            s.sendall(b"\x05\x01\x00")
            self.assertEqual(s.recv(2), b"\x05\x00")

            # CONNECT to 127.0.0.1:<http_port> (ATYP=1 IPv4)
            s.sendall(
                b"\x05\x01\x00\x01"
                + socket.inet_aton("127.0.0.1")
                + struct.pack("!H", self.http_port)
            )
            reply = s.recv(10)
            self.assertEqual(reply[:2], b"\x05\x00")

            s.sendall(
                f"GET /socks-ok HTTP/1.1\r\nHost: 127.0.0.1:{self.http_port}\r\nConnection: close\r\n\r\n".encode(
                    "ascii"
                )
            )
            chunks = []
            while True:
                data = s.recv(4096)
                if not data:
                    break
                chunks.append(data)
        resp = b"".join(chunks)
        self.assertIn(b"PATH=/socks-ok", resp)

    def test_rejects_fake_ip_via_connect(self):
        with socket.create_connection(("127.0.0.1", self.bridge_port), timeout=5) as s:
            s.sendall(b"CONNECT 198.18.0.9:443 HTTP/1.1\r\nHost: 198.18.0.9:443\r\n\r\n")
            resp = s.recv(4096)
        self.assertIn(b"502 Bad Gateway", resp)


class TestCLIBehavior(unittest.TestCase):
    def test_version_flag(self):
        proc = subprocess.run(
            [sys.executable, str(BIN_PATH), "--version"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertIn(f"direct-run {dr.__version__}", proc.stdout)

    def test_missing_command_returns_127_without_traceback(self):
        proc = subprocess.run(
            [sys.executable, str(BIN_PATH), "definitely_nonexistent_binary_xyz_987654"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 127)
        self.assertIn("command not found", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_non_darwin_guard(self):
        with mock.patch.object(dr.platform, "system", return_value="Linux"):
            rc = dr.main()
        self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
