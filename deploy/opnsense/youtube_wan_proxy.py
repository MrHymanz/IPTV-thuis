#!/usr/local/bin/python3
"""Private CONNECT relay for the TV's YouTube player; TLS stays end to end."""
import ipaddress
import argparse
import select
import socket
import socketserver
import threading
from urllib.parse import urlsplit

LISTEN = ('127.0.0.1', 3129)
CLIENTS = frozenset()
DOMAINS = ('youtube.com', 'youtube-nocookie.com', 'youtu.be', 'googlevideo.com',
           'ytimg.com', 'googleapis.com', 'google.com', 'gstatic.com',
           'googleusercontent.com', 'ggpht.com')


def destination(authority):
    try:
        value = urlsplit('//'+authority)
        host = (value.hostname or '').lower().rstrip('.')
        if (value.username is not None or value.password is not None or value.port != 443
                or value.path or value.query or value.fragment or len(host)>253
                or not any(host == domain or host.endswith('.'+domain) for domain in DOMAINS)):
            raise ValueError()
        return host
    except ValueError:
        raise ValueError('Destination denied') from None


def connect(host):
    addresses = socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)
    for _, _, _, _, address in addresses:
        if not ipaddress.ip_address(address[0]).is_global:
            continue
        try:
            # OPNsense's ordinary default route is WAN; this locally generated
            # connection is separate from the TV's tagged VPN forwarding rule.
            return socket.create_connection(address, timeout=10)
        except OSError:
            pass
    raise OSError('No public destination reachable')


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        upstream = None
        try:
            self.connection.settimeout(10)
            if self.client_address[0] not in self.server.clients:
                self.reply(403)
                return
            line = self.rfile.readline(4097)
            if len(line)>4096:
                self.reply(400)
                return
            parts = line.decode('ascii').strip().split()
            if len(parts)!=3 or parts[0]!='CONNECT' or parts[2] not in ('HTTP/1.0','HTTP/1.1'):
                self.reply(405)
                return
            host = destination(parts[1])
            size = len(line)
            while True:
                header = self.rfile.readline(4097)
                size += len(header)
                if size>16384 or not header:
                    self.reply(400)
                    return
                if header in (b'\r\n',b'\n'):
                    break
            upstream = self.server.connector(host)
            self.wfile.write(b'HTTP/1.1 200 Connection Established\r\n\r\n')
            self.wfile.flush()
            self.connection.settimeout(300)
            upstream.settimeout(300)
            while True:
                ready, _, _ = select.select([self.connection,upstream],[],[],300)
                if not ready:
                    break
                for source in ready:
                    data = source.recv(65536)
                    if not data:
                        return
                    (upstream if source is self.connection else self.connection).sendall(data)
        except (ValueError,UnicodeError):
            self.reply(403)
        except (OSError,TimeoutError):
            if upstream is None:
                self.reply(502)
        finally:
            if upstream is not None:
                upstream.close()

    def reply(self, status):
        try:
            self.wfile.write(('HTTP/1.1 '+str(status)+' Proxy response\r\nContent-Length: 0\r\nConnection: close\r\n\r\n').encode())
            self.wfile.flush()
        except OSError:
            pass


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 32

    def __init__(self, address=LISTEN, clients=CLIENTS, connector=connect):
        self.clients, self.connector = frozenset(clients), connector
        self.slots = threading.BoundedSemaphore(32)
        super().__init__(address, Handler)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request,address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request,address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        pass  # Never log client headers, signed media addresses or tokens.


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--listen',default=LISTEN[0],type=ipaddress.IPv4Address)
    parser.add_argument('--port',default=LISTEN[1],type=int)
    parser.add_argument('--allow-client',action='append',default=[],type=ipaddress.IPv4Address)
    args = parser.parse_args()
    if not 1024<=args.port<=65535:
        parser.error('Use an unprivileged TCP port')
    with Server((str(args.listen),args.port),{str(ip) for ip in args.allow_client}) as server:
        server.serve_forever()
