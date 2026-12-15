"""Synthetic local MPEG-TS audio metadata; no provider streams are opened."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock, patch


@unittest.skipUnless(os.environ.get('DISPLAY') and shutil.which('mpv') and shutil.which('ffmpeg'),
                     'X11/mpv/ffmpeg required')
class NativeSpokenAudioTests(unittest.TestCase):
    def clip(self,root,mixed):
        target=str(Path(root)/('mixed.ts' if mixed else 'spoken.ts'))
        command=['ffmpeg','-v','error','-f','lavfi','-i','color=blue:s=160x90:r=10',
                 '-f','lavfi','-i','sine=frequency=440:sample_rate=48000']
        if mixed:command+=['-f','lavfi','-i','sine=frequency=880:sample_rate=48000']
        command+=['-map','0:v','-map','1:a']
        if mixed:command+=['-map','2:a']
        command+=['-metadata:s:a:0','language=gos']
        if mixed:command+=['-metadata:s:a:1','language=dut']
        command+=['-t','8','-c:v','mpeg2video','-c:a','mp2','-f','mpegts',target]
        subprocess.run(command,check=True,capture_output=True,timeout=15)
        return target

    def test_player_rejects_spoken_only_but_plays_normal_audio_from_mixed_source(self):
        import tkinter as tk
        from mijntv.player import Player
        with tempfile.TemporaryDirectory() as root:
            mixed=self.clip(root,True);spoken=self.clip(root,False)
            window=tk.Tk();window.geometry('320x180');window.update()
            player=None
            try:
                with patch('mijntv.player.audio_device',return_value='alsa/null'):
                    player=Player(window.winfo_id(),hwdec='no')
                player.play(spoken)
                deadline=time.monotonic()+8
                while time.monotonic()<deadline and not player.audio_rejected:
                    window.update();time.sleep(.03)
                self.assertTrue(player.audio_rejected)
                self.assertIsNone(player.audio_choice)
                player.play(mixed)
                deadline=time.monotonic()+8
                while time.monotonic()<deadline and (player.audio_choice != 2 or player.snapshot().get('aid') != 2):
                    window.update();time.sleep(.03)
                self.assertEqual(player.audio_choice,2)
                self.assertEqual(player.snapshot().get('aid'),2)
                self.assertFalse(player.audio_rejected)
            finally:
                if player:player.close()
                window.destroy()

    def test_mobile_rejects_spoken_source_and_retries_normal_primary_variant(self):
        import functools
        from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
        import threading
        from mijntv.store import Store
        from mijntv.streams import StreamHub
        from mijntv.recordings import Recordings
        from mijntv.mobile import MobilePlayback
        class Files(SimpleHTTPRequestHandler):
            def log_message(self,*args):pass
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ,{'IPTV_RECORDING_DIR':root+'/recordings'}):
            self.clip(root,False);self.clip(root,True)
            server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Files,directory=root))
            threading.Thread(target=server.serve_forever,daemon=True).start()
            store=Store(root+'/data')
            store.import_playlist('#EXTM3U\n#EXTINF:-1 tvg-id="test" group-title="Bad",Spoken\n'
                +f'http://127.0.0.1:{server.server_port}/spoken.ts\n'
                +'#EXTINF:-1 tvg-id="test" group-title="Good",Normal\n'
                +f'http://127.0.0.1:{server.server_port}/mixed.ts\n')
            bad=next(c['id'] for c in store.catalog()['items'] if c['name']=='Spoken')
            store.add_favorite(bad)
            hub=StreamHub(store);recordings=Recordings(store,hub);mobile=MobilePlayback(store,recordings,hub)
            try:
                first=mobile.start({'kind':'live','id':bad})
                deadline=time.monotonic()+20
                while time.monotonic()<deadline:
                    status=mobile.status(first['token'])
                    if status['state']=='error':break
                    time.sleep(.1)
                self.assertEqual(status['failure'],'spoken_subtitles')
                self.assertEqual(status['state'],'error')
                self.assertNotIn(bad,[c['id'] for c in store.favorites(True)[0]['sources']])
                second=mobile.start({'kind':'live','id':bad,'session':first['token'],'retry':True})
                deadline=time.monotonic()+20
                while time.monotonic()<deadline:
                    status=mobile.status(second['token'])
                    if status['ready'] or status['state']=='error':break
                    time.sleep(.1)
                self.assertTrue(status['ready'],status)
                self.assertEqual(status['account_role'],'primary')
                self.assertNotEqual(status['failure'],'spoken_subtitles')
            finally:
                mobile.close();recordings.close();hub.close();server.shutdown();server.server_close()

    def test_mobile_mapping_excludes_spoken_track_without_losing_normal_audio(self):
        import json
        with tempfile.TemporaryDirectory() as root:
            mixed=self.clip(root,True);target=str(Path(root)/'normal.ts')
            subprocess.run(['ffmpeg','-v','error','-i',mixed,'-map','0:v:0?','-map','0:a?',
                            '-map','-0:a:m:language:gos?','-c','copy','-f','mpegts',target],
                           check=True,capture_output=True,timeout=15)
            result=subprocess.run(['ffprobe','-v','quiet','-show_streams','-of','json',target],
                                  capture_output=True,text=True,check=True,timeout=10)
            audio=[s for s in json.loads(result.stdout)['streams'] if s['codec_type']=='audio']
            self.assertEqual([s['tags'].get('language') for s in audio],['dut'])
