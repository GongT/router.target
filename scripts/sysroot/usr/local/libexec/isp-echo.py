from __future__ import annotations

import html
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        host = html.escape(self.headers.get("Host", ""))
        body = f"<!doctype html><title>ISP echo</title><p>Host: {host}</p>\n".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class IPv6Server(ThreadingHTTPServer):
    address_family = socket.AF_INET6

    def server_bind(self) -> None:
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        super().server_bind()


with (
    ThreadingHTTPServer(("198.18.0.1", 80), Handler) as ipv4,
    IPv6Server(("2001:db8:ffff::1", 80), Handler) as ipv6,
):
    Thread(target=ipv6.serve_forever, daemon=True).start()
    ipv4.serve_forever()
