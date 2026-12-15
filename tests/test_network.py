import socket
import struct
import unittest
from unittest.mock import patch
from mijntv.network import local_admin_urls


class NetworkAddressesTests(unittest.TestCase):
    def test_only_connected_lan_addresses_are_shown_without_duplicates(self):
        interfaces=['lo','eth0','wlan0','eth1','eth2','docker0','wg0','veth123','br-a','eth3']
        addresses={'eth0':'192.168.11.10','wlan0':'192.168.1.40','eth1':'192.168.11.10',
                   'eth2':'169.254.2.3','eth3':'10.0.0.8'}
        def ioctl(fd,operation,request):
            name=request.split(b'\0')[0].decode()
            self.assertNotIn(name,['lo','docker0','wg0','veth123','br-a'])
            if operation==0x8913:
                return b'\0'*16+struct.pack('H',1 if name=='eth3' else 0x41)+b'\0'*20
            return b'\0'*20+socket.inet_aton(addresses[name])+b'\0'*16
        with patch('mijntv.network.socket.if_nameindex',return_value=list(enumerate(interfaces))), patch('mijntv.network.fcntl.ioctl',side_effect=ioctl):
            self.assertEqual(local_admin_urls(8090),['http://192.168.1.40:8090/admin','http://192.168.11.10:8090/admin'])

    def test_interface_without_ipv4_or_network_failure_does_not_break_menu(self):
        with patch('mijntv.network.socket.if_nameindex',return_value=[(1,'eth0')]), patch('mijntv.network.fcntl.ioctl',side_effect=OSError):
            self.assertEqual(local_admin_urls(8080),[])
        with patch('mijntv.network.socket.socket',side_effect=OSError):
            self.assertEqual(local_admin_urls(8080),[])
