"""Local LAN IPv4 addresses for the native TV's administration footer.

Uses interface ioctls only: no DNS lookups, internet requests or routing changes.
The administration server currently listens on IPv4.
"""
import fcntl
import ipaddress
import socket
import struct


EXCLUDED = ('lo', 'docker', 'veth', 'br-', 'virbr', 'wg', 'tun', 'tap', 'tailscale', 'zt')


def local_admin_urls(port):
    addresses = set()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            for _, name in socket.if_nameindex():
                if name.startswith(EXCLUDED):
                    continue
                request = struct.pack('256s', name.encode()[:15])
                try:
                    flags = struct.unpack_from('H', fcntl.ioctl(probe.fileno(), 0x8913, request), 16)[0]
                    if flags & 0x41 != 0x41:  # Interface must be up with a working link.
                        continue
                    response = fcntl.ioctl(probe.fileno(), 0x8915, request)
                    address = ipaddress.IPv4Address(response[20:24])
                    if not (address.is_loopback or address.is_link_local or address.is_unspecified or address.is_multicast):
                        addresses.add(address)
                except (OSError, ValueError):
                    continue
    except OSError:
        pass
    return [f'http://{address}:{int(port)}/admin' for address in sorted(addresses)]
