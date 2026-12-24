import importlib.util
import os
from pathlib import Path
import socketserver
import tempfile
import threading
import unittest
from unittest.mock import Mock,patch
from mijntv.network_control import NetworkControl

spec=importlib.util.spec_from_file_location('host_network',Path(__file__).resolve().parents[1]/'deploy/libreelec/host-network.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)


class NetworkControlTests(unittest.TestCase):
    def test_real_connman_output_preserves_names_and_connection_state(self):
        rows=host.parse_services('*AR Wired                ethernet_000180838df8_cable\n*   Home Wifi            wifi_abc_123_managed_psk\n    Guest <network>      wifi_abc_456_managed_none\n*   Home-VPN             vpn_123_\n')
        self.assertEqual(len(rows),3);self.assertTrue(rows[0]['connected'])
        self.assertEqual(rows[1]['name'],'Home Wifi');self.assertTrue(rows[1]['secure'])
        self.assertFalse(rows[2]['secure'])

    def test_unavailable_host_has_honest_status_and_rejects_mutation(self):
        client=NetworkControl('/does-not-exist/host.sock')
        self.assertFalse(client.request()['available'])
        with self.assertRaises(ValueError):client.request('connect',service='wifi_x')

    def test_private_socket_roundtrip_keeps_credentials_out_of_response(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'control.sock'
            with socketserver.ThreadingUnixStreamServer(str(path),host.Handler) as server:
                server.control=Mock();server.control.request.return_value={'accepted':True,'job':{'state':'working'}}
                thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
                try:
                    result=NetworkControl(path).request('connect',service='wifi_a_b_managed_psk',password='private-test-password')
                    self.assertTrue(result['accepted']);self.assertNotIn('private-test-password',str(result))
                    server.control.request.assert_called_once_with({'action':'connect','service':'wifi_a_b_managed_psk','password':'private-test-password'})
                finally:server.shutdown();thread.join()

    def test_service_and_password_injection_rejected_before_agent_starts(self):
        with patch.object(host.subprocess,'Popen') as process:
            with self.assertRaises(ValueError):host.connect('wifi_abc; reboot','password')
            with self.assertRaises(ValueError):host.connect('wifi_a_b_managed_psk','password\nquit')
            process.assert_not_called()

    def test_agent_passes_password_as_input_without_shell_or_logging(self):
        with tempfile.TemporaryDirectory() as d:
            executable=Path(d)/'connmanctl'
            executable.write_text('''#!/usr/bin/python3
import sys,os,termios,fcntl,struct
# A password prompt must be able to access the controlling terminal.
assert os.environ['LC_ALL']=='C' and os.environ['LANG']=='C'
assert 'set convert-meta off' in open(os.environ['INPUTRC']).read()
with open('/dev/tty','rb',buffering=0) as tty:
 assert os.tcgetpgrp(tty.fileno())==os.getpgrp()
 assert struct.unpack('HHHH',fcntl.ioctl(tty.fileno(),termios.TIOCGWINSZ,b'\\0'*8))[1]>0
assert input()=="agent on"
print("Agent registered",flush=True)
assert input()=="connect wifi_a_b_managed_psk"
print("Passphrase? ",end="",flush=True)
assert input()=="test páss with spaces"
print("Connected wifi_a_b_managed_psk",flush=True)
input()
''')
            executable.chmod(0o700)
            with patch.dict(os.environ,{'PATH':d+':'+os.environ['PATH']}):
                self.assertIsNone(host.connect('wifi_a_b_managed_psk','test páss with spaces'))

    def test_connect_returns_before_changing_network_and_never_echoes_password(self):
        control=host.Control()
        with patch.object(host,'status',return_value={'networks':[{'id':'wifi_a_b_managed_psk'}]}),patch.object(host.threading,'Thread') as worker:
            response=control.request({'action':'connect','service':'wifi_a_b_managed_psk','password':'test-secret'})
            self.assertTrue(response['accepted']);self.assertNotIn('test-secret',str(response))
            worker.return_value.start.assert_called_once()
            control.lock.release()
