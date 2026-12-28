import io
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock, patch

from mijntv.backup import BackupAccount
from mijntv.mobile import MobilePlayback
from mijntv.recordings import Recordings
from mijntv.store import Store
from mijntv.streams import StreamHub, RecordingConflict


class FakeProcess:
    def __init__(self, args, **kwargs):
        self.args, self.code, self.signals = args, None, []
    def poll(self):
        return self.code
    def kill(self):
        self.code = -9
    def wait(self, timeout=None):
        return self.code
    def send_signal(self, value):
        self.signals.append(value)


class MobileTests(unittest.TestCase):
    def test_mobile_takes_primary_from_low_priority_probe(self):
        source=next(s for s in self.channel['sources'] if s['account']=='primary')
        probe=self.hub.acquire('primary-check',self.channel,source)
        selected,key=self.mobile._source(self.channel)
        self.assertEqual(selected['account'],'primary')
        self.assertTrue(probe.closed)
        self.assertNotIn('primary-check',self.hub.slots)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(self.temp.name)
        playlist = '#EXTM3U\n#EXTINF:-1 tvg-id="npo1.nl" group-title="NL| TV",NL| NPO 1 HD\nhttps://provider.test/live/viewer/test-secret/1.ts\n'
        self.store.import_playlist(playlist,'https://provider.test/get.php?username=viewer&password=test-secret')
        self.store.add_favorite(self.store.catalog()['items'][0]['id'])
        with patch('mijntv.backup.live_playlist',return_value=io.StringIO(
                playlist.replace('provider.test','backup.test').replace('viewer/test-secret','alternate/backup-secret'))):
            BackupAccount(self.store).save('https://backup.test/get.php?username=alternate&password=backup-secret')
        self.store.set_setting('recording_source','https://recorder.test/get.php?username=recorder&password=record-secret')
        self.hub = StreamHub(self.store)
        self.addCleanup(self.hub.close)
        self.recordings = Recordings(self.store,self.hub)
        self.addCleanup(self.recordings.close)
        self.mobile = MobilePlayback(self.store,self.recordings,self.hub)
        self.addCleanup(self.mobile.close)
        self.channel = self.store.favorites(playback=True)[0]
        self.patch = patch('mijntv.mobile.subprocess.Popen',side_effect=FakeProcess)
        self.process = self.patch.start()
        self.addCleanup(self.patch.stop)
        self.available = patch('mijntv.mobile.shutil.which',return_value='/usr/bin/ffmpeg')
        self.available.start()
        self.addCleanup(self.available.stop)

    def play(self, **kwargs):
        return self.mobile.start(dict(kind='live',id=self.channel['id'],**kwargs))

    def tv(self):
        source=next(s for s in self.channel['sources'] if s['account']=='primary')
        self.hub.view(self.channel,source)
        return self.hub.viewer

    def test_converter_diagnostics_keep_only_safe_failure_category(self):
        session = {'process': Mock(stderr=io.BytesIO(
            b'[http] HTTP error 403 Forbidden https://provider.test/movie/user/private-password/1.mp4\n')),
                   'failure': 'unknown'}
        self.mobile._diagnose(session)
        self.assertEqual(session['failure'], 'provider_denied')
        self.assertNotIn('private-password', session['failure'])

    def test_browser_diagnostics_are_bounded_and_never_log_client_text_or_tokens(self):
        player=self.play()
        data={'token':player['token'],'event':'video_error','code':4,'ready_state':0,'network_state':3,
              'url':'https://example.test/private-password','message':'untrusted-client-text'}
        with self.assertLogs('mijntv.stream',level='INFO') as logs:
            for _ in range(32):self.mobile.diagnostic(data)
        text='\n'.join(logs.output)
        self.assertEqual(len(logs.output),30)
        self.assertIn('event=video_error',text)
        for secret in [player['token'],'private-password','untrusted-client-text']:
            self.assertNotIn(secret,text)
        with self.assertRaises(ValueError):self.mobile.diagnostic(dict(data,code=True))
        with self.assertRaises(ValueError):self.mobile.diagnostic(dict(data,event='untrusted-client-text'))

    def test_asset_failure_reports_safe_context_without_provider_url(self):
        player=self.play()
        with self.assertLogs('mijntv.stream',level='INFO') as logs:
            with self.assertRaises(ValueError):self.mobile.asset(player['token'],'segment000000.ts')
        self.assertIn('mobile_asset_failed',logs.output[0])
        self.assertIn('reason=not_ready',logs.output[0])
        self.assertNotIn(player['token'],'\n'.join(logs.output))

    def test_movie_number_is_not_mistaken_for_http_status(self):
        session = {'process': Mock(stderr=io.BytesIO(
            b'Invalid data found when processing input https://provider.test/movie/user/password/403.mp4\n')),
                   'failure': 'unknown'}
        self.mobile._diagnose(session)
        self.assertEqual(session['failure'], 'invalid_source')

    def test_permanent_provider_error_has_actionable_message_and_no_retry(self):
        player = self.play()
        session = self.mobile.sessions[player['token']]
        session['failure'] = 'title_unavailable'
        session['process'].code = 1
        state = self.mobile.status(player['token'])
        self.assertEqual(state['state'], 'error')
        self.assertFalse(state['retryable'])
        self.assertIn('andere film', state['message'])
        self.assertIsNone(self.hub.mobile)

    def test_loading_phases_follow_actual_decoder_progress_and_playlist(self):
        player = self.play()
        session = self.mobile.sessions[player['token']]
        self.assertEqual(self.mobile.status(player['token'])['phase'], 'connecting')
        session['process'].stdout = io.BytesIO(b'frame=1\nprogress=continue\n')
        self.mobile._progress(session)
        self.assertEqual(self.mobile.status(player['token'])['phase'], 'preparing')
        (Path(session['directory'].name)/'index.m3u8').write_text('#EXTM3U')
        self.assertEqual(self.mobile.status(player['token'])['phase'], 'buffering')

    def test_native_vod_manifest_has_complete_duration_and_no_provider_addresses(self):
        signature = self.vod_fixture()
        player = self.mobile.start({'kind':'movie', 'id':'77', 'signature':signature, 'native_vod':True})
        session = self.mobile.sessions[player['token']]
        session.update(duration=18.5, duration_verified=True)
        playlist, mime = self.mobile.asset(player['token'], 'index.m3u8')
        self.assertIn(b'#EXT-X-PLAYLIST-TYPE:VOD', playlist)
        self.assertIn(b'#EXT-X-ENDLIST', playlist)
        self.assertEqual(playlist.count(b'#EXTINF:'), 19)
        self.assertIn(b'#EXTINF:0.500000,', playlist)
        self.assertNotIn(b'provider', playlist)
        self.assertNotIn(b'test-secret', playlist)
        self.assertTrue(self.mobile.status(player['token'])['native_vod'])
        with self.assertRaises(ValueError):
            self.mobile.asset(player['token'], 'segment000019.ts')

    def test_waiting_native_segment_does_not_block_tv_preemption(self):
        signature = self.vod_fixture()
        player = self.mobile.start({'kind':'movie','id':'77','signature':signature,'native_vod':True})
        self.mobile.sessions[player['token']]['duration_verified'] = True
        errors=[]
        def fetch():
            try:self.mobile.asset(player['token'],'segment000000.ts')
            except ValueError as error:errors.append(str(error))
        worker=threading.Thread(target=fetch)
        worker.start();time.sleep(.15)
        self.tv();worker.join(timeout=1)
        self.assertFalse(worker.is_alive())
        self.assertTrue(errors)
        self.assertEqual(self.mobile.sessions[player['token']]['state'],'preempted')
        self.assertEqual(self.process.call_count,1)

    def test_native_duration_probe_does_not_resurrect_a_preempted_stream(self):
        signature = self.vod_fixture()
        player = self.mobile.start({'kind':'movie','id':'77','signature':signature,'position':120,'native_vod':True})
        session = self.mobile.sessions[player['token']]
        session['duration_verified'] = True
        self.tv()
        count = self.process.call_count
        self.assertEqual(self.mobile.status(player['token'])['state'],'preempted')
        self.assertEqual(self.process.call_count,count)

    def test_unknown_native_duration_falls_back_without_losing_resume_position(self):
        signature = self.vod_fixture()
        player = self.mobile.start({'kind':'movie','id':'77','signature':signature,'position':120,'native_vod':True})
        session = self.mobile.sessions[player['token']]
        (session['output']/'index.m3u8').write_text('#EXTM3U')
        state = self.mobile.status(player['token'])
        self.assertFalse(state['native_vod'])
        self.assertEqual(state['position'],120)
        self.assertEqual(session['first_segment'],120)
        self.assertEqual(self.process.call_count,2)

    def test_native_vod_seek_kills_previous_process_and_keeps_one_account(self):
        signature = self.vod_fixture()
        player = self.mobile.start({'kind':'movie', 'id':'77', 'signature':signature, 'native_vod':True})
        session = self.mobile.sessions[player['token']]
        session['duration_verified'] = True
        old_process, old_output = session['process'], session['output']
        with self.hub.lock:
            self.mobile.seekable.restart(session, 120)
        self.assertIsNotNone(old_process.poll())
        self.assertFalse(old_output.exists())
        self.assertEqual(session['first_segment'], 120)
        self.assertEqual(session['command'][session['command'].index('-output_ts_offset')+1], '120')
        self.assertEqual(self.hub.mobile['owner'], player['token'])
        self.assertNotIn('test-secret', ' '.join(session['command']))
        self.tv()
        count = self.process.call_count
        with self.assertRaises(ValueError):
            self.mobile.asset(player['token'], 'segment000240.ts')
        self.assertEqual(self.process.call_count, count)

    def test_subtitles_on_resumed_legacy_vod_keep_input_and_new_output(self):
        from mijntv import tracks
        signature = self.vod_fixture()
        player = self.mobile.start({'kind':'movie', 'id':'77', 'signature':signature, 'position':40.2})
        session = self.mobile.sessions[player['token']]
        root = Path(session['directory'].name)
        manifest = root/'input.ffconcat'
        original = manifest.read_bytes()
        previous = session['output']
        session.update(tracks_ready=True, tracks={
            'audio':[{'id':1,'original':True,'default':True}],
            'subtitles':[{'id':2,'language':'nld','supported':True}]})
        tracks.configure(self.mobile, session, automatic=True, position=40.2)
        self.assertTrue(manifest.is_file(), 'Restart removed its provider input manifest')
        self.assertEqual(manifest.read_bytes(), original)
        self.assertTrue(session['output'].is_dir())
        self.assertNotEqual(previous, root)
        self.assertFalse(previous.exists())
        self.assertEqual(session['first_segment'], 40)
        self.assertEqual(self.hub.mobile['owner'], player['token'])

    def test_tv_uses_primary_phone_uses_backup_without_touching_tv(self):
        feed=self.tv()
        result=self.play()
        self.assertEqual(self.hub.mobile['key'],self.hub.account_key('backup'))
        self.assertIs(self.hub.viewer,feed)
        self.assertFalse(feed.closed)
        self.assertNotIn('test-secret',json.dumps(result))
        self.assertNotIn('backup-secret',json.dumps(result))
        self.assertNotIn('backup.test',json.dumps(result))
        process=self.mobile.sessions[result['token']]['process']
        self.assertNotIn('backup-secret',' '.join(process.args))

    def test_tv_preempts_phone_and_phone_can_move_to_backup(self):
        first=self.play()
        process=self.mobile.sessions[first['token']]['process']
        feed=self.tv()
        self.assertEqual(self.mobile.status(first['token'])['state'],'preempted')
        self.assertIsNotNone(process.poll())
        second=self.play(session=first['token'],retry=True)
        self.assertEqual(self.hub.mobile['key'],self.hub.account_key('backup'))
        self.assertFalse(feed.closed)
        self.assertNotEqual(first['token'],second['token'])

    def test_recording_preempts_mobile_on_same_login(self):
        result=self.play()
        self.hub.acquire('primary',self.channel,self.channel['sources'][0],recording=True)
        self.assertEqual(self.mobile.status(result['token'])['state'],'preempted')
        self.assertTrue(self.hub.slots['primary'].recording)

    def test_recording_account_is_not_used_when_viewing_accounts_are_busy(self):
        feed=self.tv()
        self.hub.reserve_account('other-viewer','backup')
        with self.assertRaises(RecordingConflict):
            self.play()
        self.process.assert_not_called()
        self.assertFalse(feed.closed)

    def test_aliases_of_same_account_do_not_create_extra_connection(self):
        self.store.set_setting('backup_source','https://alias.test/get.php?username=viewer&password=test-secret')
        self.tv()
        with self.assertRaises(RecordingConflict):
            self.play()
        self.process.assert_not_called()

    def test_live_and_recording_alias_can_share_only_the_same_channel(self):
        self.store.set_setting('recording_source','https://alias.test/get.php?username=viewer&password=test-secret')
        tv=self.tv()
        source=dict(self.channel['sources'][0],account='recording')
        feed=self.hub.acquire('secondary',self.channel,source,recording=True)
        self.assertIs(feed,tv)
        self.assertTrue(feed.recording)
        with self.assertRaises(RecordingConflict):
            self.hub.acquire('secondary',dict(self.channel,id='other-channel'),source,recording=True)
        self.assertFalse(tv.closed)

    def test_account_reservation_survives_configuration_changes(self):
        old=self.hub.account_key('primary')
        self.tv()
        self.store.set_setting('source','https://changed.test/get.php?username=new-viewer&password=new-secret')
        self.assertIn(old,self.hub.occupied_accounts())

    def test_second_phone_cannot_replace_active_session(self):
        first=self.play()
        with self.assertRaises(RecordingConflict):
            self.play(session='wrong-token')
        self.assertEqual(self.mobile.current,first['token'])
        self.assertIsNone(self.mobile.sessions[first['token']]['process'].poll())

    def test_new_phone_can_replace_expired_session_without_monitor_tick(self):
        first = self.play()
        session = self.mobile.sessions[first['token']]
        session['seen'] = time.monotonic() - 46
        second = self.play()
        self.assertNotEqual(first['token'], second['token'])
        self.assertIsNotNone(session['process'].poll())
        self.assertNotIn(first['token'], self.mobile.sessions)

    def test_new_phone_can_replace_exited_transcoder(self):
        first = self.play()
        self.mobile.sessions[first['token']]['process'].code = 1
        second = self.play()
        self.assertNotEqual(first['token'], second['token'])
        self.assertNotIn(first['token'], self.mobile.sessions)

    def test_tv_archive_reserves_primary_and_preempts_phone(self):
        first=self.play()
        self.recordings.reserve_archive(lambda:None)
        self.assertEqual(self.mobile.status(first['token'])['state'],'preempted')
        second=self.play(session=first['token'])
        self.assertEqual(self.hub.mobile['key'],self.hub.account_key('backup'))
        self.recordings.release_archive()
        self.assertNotIn(self.hub.account_key('primary'),self.hub.external_accounts.values())

    def test_session_expires_and_releases_provider_connection(self):
        result=self.play()
        session=self.mobile.sessions[result['token']]
        session['seen']=time.monotonic()-46
        self.mobile.expire()
        self.assertIsNone(self.hub.mobile)
        self.assertIsNotNone(session['process'].poll())
        self.assertNotIn(result['token'],self.mobile.sessions)

    def test_assets_are_private_and_path_traversal_is_refused(self):
        result=self.play()
        root=Path(self.mobile.sessions[result['token']]['directory'].name)
        (root/'index.m3u8').write_text('#EXTM3U\nsegment000001.ts\n')
        self.assertEqual(self.mobile.asset(result['token'],'index.m3u8')[1],'application/vnd.apple.mpegurl')
        for path in ['../input.ffconcat','input.ffconcat','/etc/passwd','segment1.ts']:
            with self.assertRaises(ValueError):
                self.mobile.asset(result['token'],path)
        self.mobile.stop(result['token'])
        with self.assertRaises(ValueError):
            self.mobile.asset(result['token'],'index.m3u8')

    def test_recording_playback_and_pause_do_not_use_provider_accounts(self):
        directory=Path(self.temp.name)/'recordings'
        directory.mkdir(exist_ok=True)
        (directory/'recording.ts').write_bytes(b'fixture')
        with self.store.connect() as db:
            db.execute('INSERT INTO recordings VALUES (?,?,?,?,?,?,?,?,?)',
                       ('recording',self.channel['id'],'NPO 1','Test opname',0,100,'completed',str(directory),''))
        self.tv()
        self.hub.reserve_account('other','backup')
        with patch.object(self.mobile,'duration',return_value=100):
            result=self.mobile.start({'kind':'recording','id':'recording','position':15})
        session=self.mobile.sessions[result['token']]
        self.assertIsNone(self.hub.mobile)
        self.assertEqual(result['position'],15)
        self.mobile.pause(result['token'],True)
        self.mobile.pause(result['token'],False)
        self.assertEqual(session['process'].signals,[signal.SIGSTOP,signal.SIGCONT])
        self.assertEqual(session['kind'],'recording')

    def vod_fixture(self):
        def response(configuration, action, **params):
            return {'get_vod_categories': [{'category_id': '1', 'category_name': 'HBO'}],
                    'get_vod_streams': [{'stream_id': '77', 'name': 'Testfilm', 'category_id': '1', 'container_extension': 'mkv'}],
                    'get_vod_info': {'info': {'duration_secs': 3600}, 'movie_data': {'container_extension': 'mkv'}},
                    'get_series_categories': [{'category_id': '1', 'category_name': 'Netflix'}],
                    'get_series': [{'series_id': '77', 'name': 'Testserie', 'category_id': '1'}],
                    'get_series_info': {'info': {}, 'episodes': {'1': [{'id': '88', 'title': 'Aflevering', 'info': {'duration_secs': 1800}}]}}}[action]
        patcher = patch.object(self.mobile.vod.provider, 'request', side_effect=response)
        patcher.start()
        self.addCleanup(patcher.stop)
        return self.mobile.vod.catalog('movie')['signature']

    def test_failed_movie_retries_alternative_with_same_logical_id(self):
        signature = self.vod_fixture()
        with self.store.connect() as db:
            row = dict(db.execute("SELECT * FROM vod_items WHERE kind='movie' AND id='77'").fetchone())
            data = json.loads(row['data']);data.update(year='2001')
            db.execute("UPDATE vod_items SET data=? WHERE kind='movie' AND id='77'", (json.dumps(data),))
            data['id']='78';row.update(id='78',data=json.dumps(data))
            db.execute('INSERT INTO vod_items VALUES (?,?,?,?,?,?,?,?,?)',tuple(row.values()))
            db.execute("DELETE FROM vod_discovery WHERE kind='movie'")
        request = {'kind':'movie', 'id':'77', 'signature':signature}
        first = self.mobile.start(request)
        failed = self.mobile.sessions[first['token']]
        self.assertEqual(failed['vod_source_id'], '77')
        failed['process'].code=1;failed['failure']='title_unavailable'
        self.assertTrue(self.mobile.status(first['token'])['retryable'])
        second = self.mobile.start(dict(request, session=first['token'],retry=True))
        current = self.mobile.sessions[second['token']]
        self.assertEqual(current['id'], '77')
        self.assertEqual(current['vod_source_id'], '78')
        self.assertIn('/78.mkv', (Path(current['directory'].name)/'input.ffconcat').read_text())
        self.assertEqual(len([s for s in self.mobile.sessions.values() if s['process'].poll() is None]), 1)

    def test_movie_playback_keeps_credentials_in_private_manifest_and_resumes(self):
        signature = self.vod_fixture()
        result = self.mobile.start({'kind': 'movie', 'id': '77', 'signature': signature, 'position': 123})
        session = self.mobile.sessions[result['token']]
        self.assertEqual(result['title'], 'Testfilm')
        self.assertEqual(result['position'], 123)
        self.assertEqual(result['duration'], 3600)
        self.assertEqual(session['account'], self.hub.account_key('primary'))
        self.assertNotIn('test-secret', json.dumps(result))
        self.assertNotIn('test-secret', ' '.join(session['process'].args))
        manifest = Path(session['directory'].name)/'input.ffconcat'
        self.assertIn('/movie/viewer/test-secret/77.mkv', manifest.read_text())
        self.assertEqual(manifest.stat().st_mode & 0o777, 0o600)
        self.mobile.pause(result['token'], True)
        self.assertEqual(session['process'].signals, [signal.SIGSTOP])
        self.tv()
        self.assertEqual(self.mobile.status(result['token'])['state'], 'preempted')

    def test_vod_never_uses_backup_ids_or_interrupts_an_active_tv(self):
        signature = self.vod_fixture()
        tv = self.tv()
        with self.assertRaises(RecordingConflict):
            self.mobile.start({'kind': 'movie', 'id': '77', 'signature': signature})
        self.assertFalse(tv.closed)
        self.process.assert_not_called()

    def test_free_accounts_in_error_cooldown_are_retried_instead_of_reported_busy(self):
        first = self.play()
        self.mobile._stop(self.mobile.sessions[first['token']], 'error')
        second = self.play(session=first['token'])
        self.assertEqual(self.mobile.sessions[second['token']]['account'], self.hub.account_key('backup'))
        self.mobile._stop(self.mobile.sessions[second['token']], 'error')
        with self.assertLogs('mijntv.stream', level='INFO') as captured:
            third = self.play(session=second['token'], retry=True)
        self.assertEqual(third['state'], 'loading')
        self.assertIn('recovery=True', ' '.join(captured.output))
        self.assertNotIn('secret', ' '.join(captured.output))

    def test_cooldown_retry_never_takes_a_tv_account(self):
        tv = self.tv()
        key = self.hub.account_key('backup')
        self.mobile.avoid[key] = time.monotonic()+45
        result = self.play()
        self.assertEqual(self.mobile.sessions[result['token']]['account'], key)
        self.assertFalse(tv.closed)

    def test_archive_restriction_explains_why_a_free_backup_cannot_be_used(self):
        self.tv()
        with self.assertRaisesRegex(RecordingConflict, 'backupaccount kan dit archief niet overnemen'):
            self.mobile._source(self.channel, archive=True)

    def test_episode_uses_selected_series_episode_and_actual_duration(self):
        signature = self.vod_fixture()
        self.mobile.vod.catalog('series')
        self.mobile.vod.detail('series', '77')
        result = self.mobile.start({'kind': 'episode', 'id': '88', 'signature': signature})
        self.assertEqual(result['title'], 'Aflevering')
        self.assertEqual(result['channel'], 'Testserie')
        self.assertEqual(result['duration'], 1800)
        session = self.mobile.sessions[result['token']]
        self.assertIn('/series/viewer/test-secret/88.mp4', (Path(session['directory'].name)/'input.ffconcat').read_text())


class QuietFiles(SimpleHTTPRequestHandler):
    def log_message(self,*args):
        pass


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg needed for real HLS playback')
class MobileHLSIntegration(unittest.TestCase):
    def test_resumed_legacy_hls_with_dutch_subtitles_survives_automatic_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'sub.srt').write_text('1\n00:00:02,000 --> 00:00:05,000\nProefondertiteling\n')
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=160x90:rate=25',
                            '-f','lavfi','-i','sine=frequency=440','-i',str(root/'sub.srt'),
                            '-t','8','-c:v','libx264','-preset','ultrafast','-threads','1',
                            '-c:a','aac','-c:s','srt','-metadata:s:s:0','language=nld',str(root/'video.mkv')],
                           capture_output=True,check=True)
            store=Store(root/'data');hub=StreamHub(store);recordings=Recordings(store,hub);vod=Mock()
            vod.playback.return_value={'url':str(root/'video.mkv'),
                'configuration':('fixture',{},'signature'),'title':'Proefvideo','label':'Film','duration':8}
            mobile=MobilePlayback(store,recordings,hub,vod)
            try:
                player=mobile.start({'kind':'episode','id':'7','signature':'signature','position':2.2})
                deadline=time.monotonic()+15
                while time.monotonic()<deadline:
                    state=mobile.status(player['token'])
                    if state['ready'] or state['state']=='error':break
                    time.sleep(.1)
                self.assertTrue(state['ready'],state)
                self.assertFalse(state['native_vod'])
                self.assertEqual(state['tracks']['subtitle_id'],2)
                session=mobile.sessions[player['token']]
                self.assertEqual(session['seek_generation'],1)
                self.assertTrue((Path(session['directory'].name)/'input.ffconcat').exists())
                self.assertIn(b'LANGUAGE="nld"',mobile.asset(player['token'],'index.m3u8')[0])
                playlist=mobile.asset(player['token'],'video.m3u8')[0].decode()
                name=next(line for line in playlist.splitlines() if line.endswith('.ts'))
                segment=mobile.asset(player['token'],name)[0]
                (root/'segment.ts').write_bytes(segment)
                result=subprocess.run(['ffprobe','-v','error','-show_entries','stream=codec_name',
                                       '-of','json',str(root/'segment.ts')],capture_output=True)
                self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
                self.assertTrue({'h264','aac'} <= {s['codec_name'] for s in json.loads(result.stdout)['streams']})
            finally:
                mobile.close();recordings.close();hub.close()

    def test_native_subtitles_and_audio_selection_share_one_seekable_session(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'sub.srt').write_text('1\n00:00:02,000 --> 00:00:03,500\nHallo wereld\n\n2\n00:00:06,000 --> 00:00:07,000\nTweede zin\n')
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=160x90:rate=25',
                            '-f','lavfi','-i','sine=frequency=440','-f','lavfi','-i','sine=frequency=880',
                            '-i',str(root/'sub.srt'),'-map','0:v','-map','1:a','-map','2:a','-map','3:s',
                            '-t','9','-c:v','libx264','-preset','ultrafast','-threads','1','-c:a','aac','-c:s','srt',
                            '-metadata:s:a:0','language=eng','-metadata:s:a:1','language=nld',
                            '-metadata:s:s:0','language=nld',str(root/'video.mkv')],check=True,capture_output=True)
            http=ThreadingHTTPServer(('127.0.0.1',0),partial(QuietFiles,directory=directory))
            threading.Thread(target=http.serve_forever,daemon=True).start()
            store=Store(root/'data');hub=StreamHub(store);recordings=Recordings(store,hub);vod=Mock()
            vod.playback.return_value={'url':'http://127.0.0.1:'+str(http.server_port)+'/video.mkv',
                'configuration':('fixture',{},'signature'),'title':'Proefvideo','label':'Film','duration':9}
            mobile=MobilePlayback(store,recordings,hub,vod)
            try:
                player=mobile.start({'kind':'movie','id':'7','signature':'signature','native_vod':True})
                def ready():
                    deadline=time.monotonic()+15
                    while time.monotonic()<deadline:
                        state=mobile.status(player['token'])
                        if state['ready'] or state['state']=='error':return state
                        time.sleep(.1)
                    self.fail('Proefvideo niet op tijd gereed')
                state=ready();self.assertTrue(state['ready'],state);self.assertTrue(state['native_vod'],state)
                self.assertEqual(len(state['tracks']['audio']),2)
                self.assertEqual(state['tracks']['subtitle_id'],3)
                master=mobile.asset(player['token'],'index.m3u8')[0].decode()
                self.assertIn('LANGUAGE="nld"',master);self.assertIn('video.m3u8',master)
                subtitle=mobile.asset(player['token'],'caption000002.vtt')[0].decode()
                self.assertIn('Hallo wereld',subtitle);self.assertIn('MPEGTS:126000',subtitle)
                self.assertIn('caption000006.vtt',mobile.asset(player['token'],'captions.m3u8')[0].decode())
                old=mobile.sessions[player['token']]['process']
                changed=mobile.select_tracks({'token':player['token'],'audio':2,'subtitle':None,'position':4})
                self.assertEqual(changed['token'],player['token']);self.assertIsNotNone(old.poll())
                state=ready();self.assertTrue(state['ready'],state)
                self.assertEqual(state['tracks']['audio_id'],2);self.assertIsNone(state['tracks']['subtitle_id'])
                session=mobile.sessions[player['token']]
                self.assertEqual(session['command'][session['command'].index('-map',session['command'].index('-map')+1)+1],'0:2?')
                self.assertNotIn('SUBTITLES',mobile.asset(player['token'],'index.m3u8')[0].decode())
                with self.assertRaises(ValueError):mobile.select_tracks({'token':player['token'],'audio':99,'subtitle':None,'position':4})
                self.assertEqual(len(mobile.sessions),1)
            finally:
                mobile.close();recordings.close();hub.close();http.shutdown();http.server_close()

    def test_movie_and_episode_have_short_playable_segments_including_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=25',
                            '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000', '-t', '10',
                            '-c:v', 'libx264', '-preset', 'ultrafast', '-threads', '1', '-c:a', 'aac',
                            '-movflags', '+faststart', str(root/'video.mp4')], check=True, capture_output=True)
            http = ThreadingHTTPServer(('127.0.0.1', 0), partial(QuietFiles, directory=directory))
            threading.Thread(target=http.serve_forever, daemon=True).start()
            store = Store(root/'data')
            hub = StreamHub(store)
            recordings = Recordings(store, hub)
            vod = Mock()
            vod.playback.return_value = {'url': 'http://127.0.0.1:'+str(http.server_port)+'/video.mp4',
                                         'configuration': ('fixture', {}, 'signature'), 'title': 'Film',
                                         'label': 'Film', 'duration': 10}
            mobile = MobilePlayback(store, recordings, hub, vod)
            try:
                for kind, offset in [('movie', 0), ('episode', 3)]:
                    with self.subTest(kind=kind):
                        with self.assertLogs('mijntv.stream', level='INFO') as captured:
                            player = mobile.start({'kind': kind, 'id': '7', 'signature': 'signature', 'position': offset})
                            deadline = time.monotonic()+12
                            while time.monotonic() < deadline:
                                state = mobile.status(player['token'])
                                if state['ready'] or state['state'] == 'error':
                                    break
                                time.sleep(.1)
                        self.assertTrue(state['ready'], state)
                        self.assertEqual(state['position'], offset)
                        playlist, _ = mobile.asset(player['token'], 'index.m3u8')
                        lengths = [float(line.split(':')[1].rstrip(',')) for line in playlist.decode().splitlines() if line.startswith('#EXTINF:')]
                        self.assertTrue(lengths)
                        self.assertLessEqual(max(lengths), 1.1)
                        segment = next(line for line in playlist.decode().splitlines() if line.endswith('.ts'))
                        data, _ = mobile.asset(player['token'], segment)
                        (root/'segment.ts').write_bytes(data)
                        probe = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_name',
                                                '-of', 'json', str(root/'segment.ts')], capture_output=True, check=True)
                        self.assertTrue({'h264', 'aac'} <= {stream['codec_name'] for stream in json.loads(probe.stdout)['streams']})
                        self.assertIn('mobile_ready', ' '.join(captured.output))
                        mobile.stop(player['token'])
            finally:
                mobile.close(); recordings.close(); hub.close(); http.shutdown(); http.server_close()

    def test_native_vod_can_seek_forward_backward_and_resume_without_new_session(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=320x180:rate=25',
                            '-f','lavfi','-i','sine=frequency=440:sample_rate=48000','-t','18',
                            '-c:v','libx264','-preset','ultrafast','-threads','1','-c:a','aac',
                            '-movflags','+faststart',str(root/'video.mp4')],capture_output=True,check=True)
            http = ThreadingHTTPServer(('127.0.0.1',0),partial(QuietFiles,directory=directory))
            threading.Thread(target=http.serve_forever,daemon=True).start()
            store = Store(root/'data'); hub = StreamHub(store); recordings = Recordings(store,hub)
            vod = Mock()
            # Deliberately wrong provider duration: the actual file must win.
            vod.playback.return_value = {'url':'http://127.0.0.1:'+str(http.server_port)+'/video.mp4',
                'configuration':('fixture',{},'signature'),'title':'Film','label':'Film','duration':8}
            mobile = MobilePlayback(store,recordings,hub,vod)
            try:
                player = mobile.start({'kind':'movie','id':'7','signature':'signature','position':3,'native_vod':True})
                deadline = time.monotonic()+15
                while time.monotonic()<deadline:
                    state = mobile.status(player['token'])
                    if state['ready'] or state['state']=='error':break
                    time.sleep(.1)
                self.assertTrue(state['ready'],state)
                self.assertTrue(state['native_vod'])
                self.assertAlmostEqual(state['duration'],18,delta=.1)
                self.assertEqual(state['initial_position'],3)
                playlist,_ = mobile.asset(player['token'],'index.m3u8')
                self.assertIn(b'#EXT-X-START:TIME-OFFSET=3',playlist)
                self.assertIn(b'segment000017.ts',playlist)
                starts=[]
                for index in (3,12,1):
                    data,_ = mobile.asset(player['token'],'segment'+format(index,'06d')+'.ts')
                    path=root/'segment.ts';path.write_bytes(data)
                    probe=subprocess.run(['ffprobe','-v','error','-select_streams','v:0',
                        '-show_entries','stream=start_time,codec_name','-of','json',str(path)],capture_output=True,check=True)
                    stream=json.loads(probe.stdout)['streams'][0]
                    self.assertEqual(stream['codec_name'],'h264')
                    starts.append(float(stream['start_time']))
                self.assertAlmostEqual(starts[1]-starts[0],9,delta=.1)
                self.assertAlmostEqual(starts[2]-starts[0],-2,delta=.1)
                session=mobile.sessions[player['token']]
                self.assertEqual(len(list(Path(session['directory'].name).glob('run-*'))),1)
                self.assertEqual(hub.mobile['owner'],player['token'])
                mobile.stop(player['token'])
                self.assertIsNone(hub.mobile)
            finally:
                mobile.close();recordings.close();hub.close();http.shutdown();http.server_close()

    def test_real_hls_is_h264_aac_and_releases_on_tv_preemption(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=320x180:rate=15',
                            '-f','lavfi','-i','sine=frequency=440:sample_rate=48000',
                            '-t','12','-c:v','mpeg2video','-c:a','mp2','-f','mpegts',str(root/'video.ts')],
                           check=True,capture_output=True)
            http=ThreadingHTTPServer(('127.0.0.1',0),partial(QuietFiles,directory=directory))
            threading.Thread(target=http.serve_forever,daemon=True).start()
            store=Store(root/'data')
            store.import_playlist('#EXTM3U\n#EXTINF:-1 tvg-id="test",Test\nhttp://127.0.0.1:'+str(http.server_port)+'/video.ts\n')
            store.add_favorite(store.catalog()['items'][0]['id'])
            hub=StreamHub(store);recordings=Recordings(store,hub);mobile=MobilePlayback(store,recordings,hub)
            try:
                channel=store.favorites(playback=True)[0]
                player=mobile.start({'id':channel['id']})
                deadline=time.monotonic()+15
                while time.monotonic()<deadline:
                    state=mobile.status(player['token'])
                    if state['ready'] or state['state']=='error':
                        break
                    time.sleep(.2)
                self.assertTrue(state['ready'],state)
                playlist,mime=mobile.asset(player['token'],'index.m3u8')
                self.assertIn(b'#EXTM3U',playlist)
                self.assertNotIn(b'http://',playlist)
                segment=next(s for s in playlist.decode().splitlines() if s.endswith('.ts'))
                data,_=mobile.asset(player['token'],segment)
                path=root/'segment.ts';path.write_bytes(data)
                probe=subprocess.run(['ffprobe','-v','error','-show_entries','stream=codec_name',
                                      '-of','json',str(path)],check=True,capture_output=True)
                codecs={s['codec_name'] for s in json.loads(probe.stdout)['streams']}
                self.assertTrue({'h264','aac'}<=codecs)
                process=mobile.sessions[player['token']]['process']
                hub.view(channel,channel['sources'][0])
                self.assertIsNotNone(process.poll())
                self.assertEqual(mobile.status(player['token'])['state'],'preempted')
            finally:
                mobile.close();recordings.close();hub.close();http.shutdown();http.server_close()
