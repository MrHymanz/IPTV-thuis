import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from unittest.mock import Mock,call

from mijntv.player import Player
from mijntv.youtube_captions import EXTRACTOR_OPTIONS,subtitle_tracks,preferred_track
from tests.test_youtube_quality import TV


class YouTubeCaptionTests(unittest.TestCase):
    def setUp(self):
        tv=self.tv=TV.__new__(TV)
        tv.playing_cast=True;tv.loading=False;tv.cast_subtitles=False;tv.cast_subtitle_state=None
        tv.player=Mock();tv.player.generation=7
        tv.player.subtitle_tracks.return_value=[{'id':1,'type':'sub','lang':'en'},
                                                {'id':2,'type':'sub','lang':'nl'}]
        tv.store=Mock();tv.root=Mock();tv.cast_playback_menu=Mock();tv.show_programme_actions=Mock();tv.start_stream=Mock()

    def test_on_off_changes_only_subtitles_and_remembers_preference(self):
        tv=self.tv
        tv.choose_cast_subtitles(True)
        self.assertEqual(tv.player.command.call_args_list,[call('set_property','sid',2),call('set_property','sub-visibility',True)])
        tv.store.set_setting.assert_called_once_with('youtube_subtitles','on',timeout=0)
        tv.choose_cast_subtitles(False)
        self.assertEqual(tv.player.command.call_args_list[-2:],[call('set_property','sid','no'),call('set_property','sub-visibility',False)])
        tv.start_stream.assert_not_called();tv.player.play.assert_not_called()

    def test_preference_applies_when_late_tracks_arrive_without_command_loop(self):
        tv=self.tv;tv.cast_subtitles=True;tv.player.subtitle_tracks.return_value=[]
        tv.apply_cast_subtitles();self.assertEqual(tv.cast_subtitle_label(),'Niet beschikbaar')
        tv.player.subtitle_tracks.return_value=[{'id':3,'type':'sub','lang':'en-orig','title':'English (auto-generated)'}]
        tv.apply_cast_subtitles();tv.apply_cast_subtitles()
        self.assertEqual(tv.player.command.call_count,4)
        tv.player.command.assert_any_call('set_property','sid',3)
        self.assertEqual(tv.cast_subtitle_label(),'Aan')
        tv.player.generation+=1;tv.apply_cast_subtitles()
        self.assertEqual(tv.player.command.call_count,6)

    def test_loading_choice_waits_for_file_and_live_tv_cannot_change_preference(self):
        tv=self.tv;tv.loading=True;tv.choose_cast_subtitles(True)
        tv.player.command.assert_not_called()
        tv.loading=False;tv.apply_cast_subtitles();self.assertEqual(tv.player.command.call_count,2)
        tv.playing_cast=False;tv.choose_cast_subtitles(False)
        self.assertTrue(tv.cast_subtitles)
        self.assertEqual(tv.store.set_setting.call_count,1)

    def test_busy_database_does_not_block_the_remote_or_prevent_caption_toggle(self):
        from mijntv.store import Store
        with tempfile.TemporaryDirectory() as folder:
            self.tv.store=Store(folder)
            with self.tv.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                started=time.monotonic();self.tv.choose_cast_subtitles(True)
                self.assertLess(time.monotonic()-started,1)
            self.assertTrue(self.tv.cast_subtitles)
            self.tv.player.command.assert_any_call('set_property','sub-visibility',True)
            self.tv.root.after.call_args.args[1]()
            self.assertEqual(self.tv.store.setting('youtube_subtitles'),'on')

    def test_menu_has_off_on_and_back_with_availability_notice(self):
        tv=self.tv;tv.player.subtitle_tracks.return_value=[]
        tv.cast_subtitles_menu()
        title,choices=tv.show_programme_actions.call_args.args
        self.assertIn('Geen ondertitels beschikbaar',title)
        self.assertEqual(choices[0][0],'Uit ✓')
        choices[1][1]();self.assertTrue(tv.cast_subtitles)

    def test_dutch_precedes_english_and_regular_precedes_auto_with_same_language(self):
        tracks=[{'id':1,'type':'sub','lang':'en','default':True},
                {'id':2,'type':'sub','lang':'nl-orig','title':'Dutch (auto-generated)'},
                {'id':3,'type':'sub','lang':'nl','title':'Dutch'}]
        self.assertEqual(preferred_track(tracks)['id'],3)
        self.assertEqual(preferred_track(tracks[:2])['id'],2)

    def test_track_metadata_does_not_expose_urls_or_unbounded_provider_text(self):
        tracks=subtitle_tracks([{'id':True,'type':'sub'}, {'id':1,'type':'audio'},
            {'id':2,'type':'sub','lang':'nl','title':'https://example.test/private','external-filename':'private-secret'}])
        self.assertEqual(len(tracks),1)
        self.assertNotIn('private',str(tracks));self.assertEqual(tracks[0]['title'],'')
        self.assertEqual(len(subtitle_tracks([{'id':i,'type':'sub'} for i in range(1,1000)])),64)

    def test_next_non_youtube_load_resets_caption_options_and_visibility(self):
        p=Player.__new__(Player);p.command=Mock();p.ended=threading.Event();p.status_lock=threading.Lock()
        p.status={};p.generation=0;p.watchdog=Mock()
        p.play('ytdl://https://example.test/video',proxy='http://proxy.test:3129',youtube=True)
        p.command.assert_any_call('set_property','options/ytdl-raw-options',dict(EXTRACTOR_OPTIONS,proxy='http://proxy.test:3129'))
        p.command.reset_mock();p.play('http://127.0.0.1:9000/private-feed')
        p.command.assert_any_call('set_property','options/ytdl-raw-options',{})
        p.command.assert_any_call('set_property','sub-visibility',True)
        p.command.assert_any_call('set_property','sid','auto')
        p.command.reset_mock();p.play('http://127.0.0.1:9000/another-feed')
        self.assertFalse(any(c.args[:2]==('set_property','sid') for c in p.command.call_args_list))


class QuietFiles(SimpleHTTPRequestHandler):
    def log_message(self,*args):pass


@unittest.skipUnless(shutil.which('mpv') and shutil.which('ffmpeg'),'Native mpv en FFmpeg nodig')
class NativeCaptionTests(unittest.TestCase):
    def test_real_mpv_hook_loads_local_caption_metadata_and_toggles_cc_without_reload(self):
        # A silent generated video and a local fake extractor. No external
        # video, subtitle text or audio is requested by this integration test.
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=blue:s=160x90:r=25',
                            '-t','8','-c:v','libx264','-preset','ultrafast','-threads','1',
                            '-movflags','+faststart',str(root/'video.mp4')],check=True,capture_output=True)
            server=ThreadingHTTPServer(('127.0.0.1',0),partial(QuietFiles,directory=directory))
            threading.Thread(target=server.serve_forever,daemon=True).start()
            data={'title':'Proefvideo','url':'http://127.0.0.1:'+str(server.server_port)+'/video.mp4',
                  'requested_subtitles':{'nl':{'ext':'vtt','name':'Nederlands','data':'WEBVTT\n\n00:00:00.000 --> 00:00:08.000\nProefondertiteling\n'}}}
            (root/'metadata.json').write_text(json.dumps(data))
            extractor=root/'extractor'
            extractor.write_text('#!/usr/bin/env python3\nimport os,sys,json\nfrom pathlib import Path\nr=Path(os.environ["CAPTION_FIXTURE"])\n(r/"arguments.json").write_text(json.dumps(sys.argv[1:]))\nprint((r/"metadata.json").read_text())\n')
            extractor.chmod(0o700);ipc=root/'mpv.sock'
            process=subprocess.Popen(['mpv','--no-config','--idle=yes','--vo=null','--ao=null','--terminal=no',
                '--input-ipc-server='+str(ipc),'--script-opts=ytdl_hook-ytdl_path='+str(extractor)],
                env=dict(os.environ,CAPTION_FIXTURE=str(root)),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            conn=socket.socket(socket.AF_UNIX);reader=None
            try:
                deadline=time.monotonic()+8
                while not ipc.exists() and time.monotonic()<deadline:time.sleep(.05)
                conn.settimeout(4);conn.connect(str(ipc));reader=conn.makefile('rb')
                player=Player.__new__(Player);player.process=process;player.connection=conn;player.lock=threading.Lock()
                player.ended=threading.Event();player.status_lock=threading.Lock();player.status={};player.generation=0;player.watchdog=Mock()
                player.play('ytdl://https://example.test/captions',youtube=True)
                sequence=0
                def get(name):
                    nonlocal sequence
                    sequence+=1;player.command('get_property',name,request_id=sequence)
                    for line in reader:
                        item=json.loads(line)
                        if item.get('request_id')==sequence:return item.get('data')
                tracks=[]
                while time.monotonic()<deadline:
                    tracks=subtitle_tracks(get('track-list'))
                    if tracks:break
                    time.sleep(.05)
                self.assertTrue(tracks,'De mpv-hook moet een lokaal ondertitelspoor laden')
                args=json.loads((root/'arguments.json').read_text())
                for flag in ('--write-subs','--write-auto-subs','--sub-langs'):self.assertIn(flag,args)
                self.assertEqual(args[args.index('--sub-langs')+1],EXTRACTOR_OPTIONS['sub-langs'])
                self.assertNotIn('--all-subs',args)
                track=preferred_track(tracks)
                player.command('set_property','sid',track['id']);player.command('set_property','sub-visibility',True)
                self.assertEqual(get('sid'),track['id']);self.assertTrue(get('sub-visibility'))
                text=''
                while time.monotonic()<deadline:
                    text=get('sub-text') or ''
                    if 'Proefondertiteling' in text:break
                    time.sleep(.05)
                self.assertIn('Proefondertiteling',text)
                player.command('set_property','sid','no');player.command('set_property','sub-visibility',False)
                self.assertFalse(get('sub-visibility'));self.assertFalse(get('sid'))
            finally:
                if reader:reader.close()
                conn.close();process.terminate()
                try:process.wait(timeout=3)
                except subprocess.TimeoutExpired:process.kill();process.wait()
                server.shutdown();server.server_close()
