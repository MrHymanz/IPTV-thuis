"""Generated local video only; never opens a provider connection."""
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
from mijntv.failback import PrimaryProbe
from mijntv.streams import StreamHub


class ProbePriorityTests(unittest.TestCase):
    def test_recording_preempts_probe_instead_of_sharing_its_disposable_feed(self):
        hub=StreamHub();self.addCleanup(hub.close)
        channel={'id':'one','label':'Test'};source={'id':'p','url':'http://example.test/stream','account':'primary'}
        probe=hub.acquire('primary-check',channel,source)
        recording=hub.acquire('secondary',channel,source,recording=True)
        self.assertTrue(probe.closed);self.assertIsNot(probe,recording)
        self.assertTrue(recording.recording);self.assertNotIn('primary-check',hub.slots)


@unittest.skipUnless(shutil.which('ffmpeg'),'ffmpeg not installed')
class NativeProbeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        class Handler(SimpleHTTPRequestHandler):
            def log_message(self,*args):pass
        self.server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Handler,directory=self.temp.name))
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        self.hub=StreamHub();self.addCleanup(self.hub.close)

    def probe(self,pattern,seconds):
        path=Path(self.temp.name)/'clip.ts'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i',pattern,'-t','12','-c:v','mpeg2video','-f','mpegts',str(path)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=15)
        source={'id':'primary','account':'primary','url':f'http://127.0.0.1:{self.server.server_port}/clip.ts'}
        probe=PrimaryProbe(self.hub,{'id':'one','label':'Test'},source)
        with patch('mijntv.failback.VALIDATION_SECONDS',seconds):result=probe.run()
        self.assertNotIn('primary-check',self.hub.slots)
        self.assertEqual(self.hub.occupied_accounts(),set())
        return result

    def test_decoded_advancing_video_passes(self):
        self.assertTrue(self.probe('testsrc2=size=160x90:rate=25',2))

    def test_persistent_black_video_does_not_pass(self):
        self.assertFalse(self.probe('color=black:size=160x90:rate=25',6))
