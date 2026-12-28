import importlib.util
from pathlib import Path
import socket
import os
import json
import shutil
import subprocess
import tempfile
import time
import threading
import unittest
from unittest.mock import Mock,patch,call

from mijntv.youtube_network import proxy_url
from mijntv.player import Player

spec=importlib.util.spec_from_file_location('youtube_wan_proxy',Path(__file__).resolve().parents[1]/'deploy/opnsense/youtube_wan_proxy.py')
relay=importlib.util.module_from_spec(spec);spec.loader.exec_module(relay)


class YouTubeProxyTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('mpv'),'mpv nodig voor de extractor-integratieproef')
    def test_native_mpv_forwards_the_proxy_to_its_extractor_without_network_requests(self):
        # A local executable replaces yt-dlp. It only records arguments and
        # fails; the ytdl:// URI cannot fall back to a native HTTP download.
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);arguments=root/'arguments.json';extractor=root/'extractor'
            extractor.write_text('#!/usr/bin/env python3\nimport json,os,sys\nfrom pathlib import Path\nPath(os.environ["IPTV_TEST_ARGS"]).write_text(json.dumps(sys.argv[1:]))\nraise SystemExit(1)\n')
            extractor.chmod(0o700);ipc=root/'mpv.sock'
            process=subprocess.Popen(['mpv','--no-config','--idle=yes','--vo=null','--ao=null','--terminal=no',
                                      '--input-ipc-server='+str(ipc),'--script-opts=ytdl_hook-ytdl_path='+str(extractor)],
                                     env=dict(os.environ,IPTV_TEST_ARGS=str(arguments)),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            connection=socket.socket(socket.AF_UNIX)
            try:
                deadline=time.monotonic()+8
                while not ipc.exists() and time.monotonic()<deadline:time.sleep(.05)
                connection.connect(str(ipc))
                player=Player.__new__(Player);player.process=process;player.connection=connection;player.lock=threading.Lock()
                player.ended=threading.Event();player.status_lock=threading.Lock();player.status={};player.generation=0;player.watchdog=Mock()
                player.play('ytdl://https://www.youtube.com/watch?v=abcdefghijk',proxy='http://proxy.test:3129')
                while not arguments.exists() and time.monotonic()<deadline:time.sleep(.05)
                self.assertTrue(arguments.exists(),'The local extractor must be invoked')
                args=json.loads(arguments.read_text())
                self.assertEqual(args[args.index('--proxy')+1],'http://proxy.test:3129')
            finally:
                connection.close();process.terminate()
                try:process.wait(timeout=3)
                except subprocess.TimeoutExpired:process.kill();process.wait()

    def server(self, clients={'127.0.0.1'}, connector=None):
        server=relay.Server(('127.0.0.1',0),clients,connector or Mock())
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        return server

    def request(self,server,request):
        with socket.create_connection(server.server_address,timeout=2) as client:
            client.sendall(request)
            return client.recv(4096)

    def test_only_approved_clients_and_youtube_destinations_can_connect(self):
        connector=Mock();server=self.server(connector=connector)
        for host in ['example.test:443','youtube.com.evil.test:443','evil-youtube.com:443',
                     '127.0.0.1:443','www.youtube.com:22','user:private@www.youtube.com:443']:
            with self.subTest(host=host):
                result=self.request(server,('CONNECT '+host+' HTTP/1.1\r\n\r\n').encode())
                self.assertIn(b'403',result)
        self.assertIn(b'405',self.request(server,b'GET http://www.youtube.com/ HTTP/1.1\r\n\r\n'))
        denied=self.server(clients=set(),connector=connector)
        self.assertIn(b'403',self.request(denied,b'CONNECT www.youtube.com:443 HTTP/1.1\r\n\r\n'))
        connector.assert_not_called()

    def test_private_dns_answer_is_never_used_as_a_proxy_destination(self):
        answers=[(socket.AF_INET,socket.SOCK_STREAM,6,'',('192.168.1.1',443))]
        with patch.object(relay.socket,'getaddrinfo',return_value=answers),patch.object(relay.socket,'create_connection') as connect:
            with self.assertRaises(OSError):relay.connect('www.youtube.com')
            connect.assert_not_called()

    def test_tunnel_preserves_bytes_without_terminating_or_inspecting_tls(self):
        left,right=socket.socketpair()
        def echo():
            with right:
                while True:
                    data=right.recv(4096)
                    if not data:return
                    right.sendall(data)
        threading.Thread(target=echo,daemon=True).start()
        connector=Mock(return_value=left);server=self.server(connector=connector)
        with socket.create_connection(server.server_address,timeout=2) as client:
            client.sendall(b'CONNECT www.youtube.com:443 HTTP/1.1\r\nHost: www.youtube.com:443\r\n\r\n')
            response=b''
            while b'\r\n\r\n' not in response:response+=client.recv(4096)
            self.assertIn(b'200 Connection Established',response)
            payload=b'opaque encrypted transport bytes\x00\x01'
            client.sendall(payload)
            self.assertEqual(client.recv(len(payload)),payload)
        connector.assert_called_once_with('www.youtube.com')

    def test_proxy_address_validation_rejects_credentials_and_paths(self):
        self.assertEqual(proxy_url('http://192.168.1.1:3129/'),'http://192.168.1.1:3129')
        for value in ['https://proxy.test','http://user:private@proxy.test','http://proxy.test/path',
                      'http://proxy.test?secret=value','http://proxy.test:99999','http://proxy.test\n',None]:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):proxy_url(value)

    def test_following_iptv_load_clears_the_youtube_only_proxy(self):
        player=Player.__new__(Player);player.command=Mock();player.ended=threading.Event()
        player.status_lock=threading.Lock();player.status={};player.generation=0;player.watchdog=Mock()
        player.play('https://www.youtube.com/watch?v=abcdefghijk',proxy='http://192.168.1.1:3129')
        player.play('http://127.0.0.1:9000/private-feed')
        calls=player.command.call_args_list
        first=calls.index(call('set_property','options/http-proxy','http://192.168.1.1:3129'))
        reset=calls.index(call('set_property','options/http-proxy',''))
        extract=calls.index(call('set_property','options/ytdl-raw-options',{'proxy':'http://192.168.1.1:3129'}))
        self.assertLess(extract,calls.index(call('loadfile','https://www.youtube.com/watch?v=abcdefghijk','replace')))
        self.assertLess(calls.index(call('set_property','options/ytdl-raw-options',{})),calls.index(call('loadfile','http://127.0.0.1:9000/private-feed','replace')))
        self.assertLess(first,reset)
        self.assertLess(reset,calls.index(call('loadfile','http://127.0.0.1:9000/private-feed','replace')))
