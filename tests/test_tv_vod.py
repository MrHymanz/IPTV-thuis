"""Direct-TV account reservations and the shared mobile/TV library."""
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from mijntv.catchup import Catchup
from mijntv.store import Store
from mijntv.vod import VOD
from mijntv.library import Library
from mijntv.recordings import Recordings
from mijntv.streams import StreamHub
from mijntv.tv_vod import NativeVOD, episode_after, resume_position, track_options


class VODFixture:
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = Store(self.directory.name)
        self.store.set_setting('source', 'https://provider.test/get.php?username=main&password=example')
        self.store.set_setting('backup_source', 'https://backup.test/get.php?username=backup&password=example')
        self.store.set_setting('recording_directory', self.directory.name)
        self.streams = StreamHub.__new__(StreamHub)
        self.streams.store = self.store
        self.streams.lock = threading.RLock()
        self.streams.slots, self.streams.feeds, self.streams.external_accounts = {}, {}, {}
        self.streams.viewer = self.streams.mobile = None
        self.recordings = Recordings(self.store, self.streams)
        provider = Catchup(self.store)
        self.movies = [{'stream_id':i, 'name':f'Film {i:02} (2001)', 'category_id':'1', 'year':'2001', 'container_extension':'mp4'} for i in range(1, 24)]
        self.series = [{'series_id':30, 'name':'Voorbeeldserie', 'category_id':'1'}]
        episodes = [{'id':100+i, 'episode_num':i, 'season':1, 'title':'Aflevering '+str(i), 'container_extension':'mp4', 'info':{'duration_secs':2400}} for i in range(1, 14)]
        episodes += [{'id':200, 'episode_num':1, 'season':2, 'title':'Nieuw seizoen', 'container_extension':'mp4'}]
        def request(configuration, action, **params):
            return {'get_vod_categories':[{'category_id':'1', 'category_name':'Toegestaan'}, {'category_id':'2', 'category_name':'Verborgen'}],
                    'get_series_categories':[{'category_id':'1', 'category_name':'Toegestaan'}],
                    'get_vod_streams':self.movies, 'get_series':self.series,
                    'get_vod_info':{'info':{'plot':'Een verhaal voor deze film.', 'duration_secs':6000}},
                    'get_series_info':{'info':{'plot':'Een serieverhaal.'}, 'episodes':{'1':episodes}}}[action]
        provider.request = Mock(side_effect=request)
        self.vod = VOD(self.store, provider)
        self.addCleanup(self.vod.close)
        self.vod.catalog('movie')
        self.vod.catalog('series')
        self.library = Library(self.store, self.vod, self.recordings, Mock())
        self.backups = Mock()
        self.backups.playback.side_effect = ValueError('Geen passende backuptitel')
        self.services = SimpleNamespace(vod=self.vod, recordings=self.recordings, library=self.library,
                                        mobile=SimpleNamespace(vod_backups=self.backups))
        self.native = NativeVOD(self.services)
        self.addCleanup(self.native.close)
        self.signature = self.vod.configuration()[2][:16]
        self.item = dict(kind='movie', id='1', signature=self.signature)


class NativeVODTests(VODFixture, unittest.TestCase):
    def test_primary_direct_playback_and_shared_ordered_progress(self):
        session = self.native.prepare(self.item, Mock(), 120)
        self.assertEqual(session['role'], 'primary')
        self.assertIn('/movie/', session['url'])
        self.backups.playback.assert_not_called()
        self.assertIn('tv-vod', self.streams.external_accounts)
        self.native.progress(300, 6000)
        snap = self.library.snapshot()
        self.assertEqual(snap['history'][0]['position'], 300)
        self.assertEqual(resume_position(snap, self.signature, 'movie', '1'), 300)
        self.native.close()
        self.assertNotIn('tv-vod', self.streams.external_accounts)

    def test_alternative_source_keeps_progress_bound_to_selected_movie(self):
        self.movies.append(dict(self.movies[0],stream_id=99,name='NL - Film 01 4K (2001)'))
        with self.store.connect() as db:
            db.execute("DELETE FROM vod_meta WHERE kind='movie'")
        self.vod.catalog('movie')
        first = self.native.prepare(self.item, Mock(), 120)
        self.assertEqual(first['source_count'], 2)
        self.vod.source_result('movie', first['source_id'], False)
        self.native.close()
        second = self.native.prepare(self.item, Mock(), 120, excluded=['1'])
        self.assertEqual(second['id'], '1')
        self.assertEqual(second['source_id'], '99')
        self.assertTrue(second['url'].endswith('/99.mp4'))
        self.native.progress(300,6000)
        snap=self.library.snapshot()
        self.assertEqual(snap['history'][0]['id'], '1')
        self.assertEqual(resume_position(snap,self.signature,'movie','1'),300)

    def test_safe_backup_match_when_primary_is_reserved_by_recording(self):
        self.streams.external_accounts['recorder'] = self.streams.account_key('primary')
        alternate = self.vod.playback('movie', '1', self.signature)
        self.backups.playback.side_effect = None
        self.backups.playback.return_value = alternate
        session = self.native.prepare(self.item, Mock())
        self.assertEqual(session['role'], 'backup')
        self.assertEqual(self.streams.external_accounts['recorder'], self.streams.account_key('primary'))
        self.assertEqual(self.streams.external_accounts['tv-vod'], self.streams.account_key('backup'))

    def test_busy_primary_without_backup_does_not_displace_recording(self):
        self.streams.external_accounts['recorder'] = self.streams.account_key('primary')
        with self.assertRaisesRegex(ValueError, 'Geen vrij kijkaccount'):
            self.native.prepare(self.item, Mock())
        self.assertEqual(set(self.streams.external_accounts), {'recorder'})

    def test_same_login_backup_cannot_bypass_primary_reservation(self):
        self.store.set_setting('backup_source', self.store.setting('source'))
        self.streams.external_accounts['recorder'] = self.streams.account_key('primary')
        self.backups.playback.side_effect = None
        self.backups.playback.return_value = self.vod.playback('movie', '1', self.signature)
        with self.assertRaises(ValueError):
            self.native.prepare(self.item, Mock())
        self.assertNotIn('tv-vod', self.streams.external_accounts)

    def test_tv_preempts_mobile_on_chosen_login_only(self):
        stop = Mock()
        self.streams.mobile = dict(key=self.streams.account_key('primary'), stop=stop)
        self.native.prepare(self.item, Mock())
        stop.assert_called_once()
        self.assertIsNone(self.streams.mobile)

    def test_hidden_categories_are_rejected_for_native_playback_too(self):
        signature = self.vod.configuration()[2]
        self.store.set_setting('mobile_vod_selection:'+signature, json.dumps({'movie':[], 'series':['1']}))
        with self.assertRaisesRegex(ValueError, 'niet vrijgegeven'):
            self.native.prepare(self.item, Mock())
        self.assertFalse(self.streams.external_accounts)

    def test_failed_library_binding_releases_login(self):
        with patch.object(self.library, 'bind', side_effect=ValueError('Profiel niet beschikbaar')):
            with self.assertRaises(ValueError):
                self.native.prepare(self.item, Mock())
        self.assertFalse(self.streams.external_accounts)
        self.assertIsNone(self.recordings.native_vod)

    def test_episode_completion_appears_as_next_on_mobile(self):
        self.vod.detail('series', '30')
        self.native.prepare(dict(kind='episode', id='101', signature=self.signature), Mock())
        self.native.progress(2400, 2400, ended=True)
        history = self.library.snapshot()['history'][0]
        self.assertEqual(history['episode']['id'], '102')
        self.assertTrue(history['next_episode'])

    def test_spoken_audio_excluded_from_track_picker(self):
        tracks = [dict(id=1, type='audio', lang='gos'), dict(id=2, type='audio', lang='eng'), dict(id=3, type='sub', lang='nld')]
        self.assertEqual([t['id'] for t in track_options(tracks, 'audio')], [2])
        self.assertEqual([t['id'] for t in track_options(tracks, 'sub')], [3])

    def test_next_episode_crosses_season_and_stops_at_series_end(self):
        episodes = [dict(id='b', season=2, number=1), dict(id='a', season=1, number=9)]
        self.assertEqual(episode_after(episodes, 'a')['id'], 'b')
        self.assertIsNone(episode_after(episodes, 'b'))
        self.assertIsNone(episode_after(episodes, 'missing'))

    def test_scheduled_recording_stops_native_player_before_connecting(self):
        import time
        self.store.import_playlist('#EXTM3U\n#EXTINF:-1 tvg-id="one.nl",NPO 1\nhttps://provider.test/live/1.ts')
        self.store.set_setting('source', 'https://provider.test/get.php?username=main&password=example')
        channel = self.store.catalog()['items'][0]['id']
        self.store.add_favorite(channel)
        order = []
        self.native.prepare(self.item, lambda: order.append('stop movie'))
        now = int(time.time())
        with self.store.connect() as db:
            db.execute('INSERT INTO recordings VALUES (?,?,?,?,?,?,?,?,?)', ('planned', channel, 'NPO 1', 'Uitzending', now, now+1800, 'queued', self.directory.name, ''))
            row = db.execute('SELECT * FROM recordings WHERE id=?', ('planned',)).fetchone()
        with patch.object(self.streams, 'acquire', side_effect=lambda *a, **kw: order.append('connect recording') or Mock()), patch.object(self.streams, 'url', return_value='http://127.0.0.1/stream/test'), patch('mijntv.recordings.subprocess.Popen', return_value=Mock()):
            self.recordings.start(row)
        self.assertEqual(order, ['stop movie', 'connect recording'])
        self.assertTrue(self.native.preempted.is_set())
        self.assertNotIn('tv-vod', self.streams.external_accounts)
        if self.recordings.manifest:
            Path(self.recordings.manifest).unlink(missing_ok=True)

    def test_preempted_preparation_cannot_open_url_later(self):
        self.native.prepare(self.item, Mock())
        self.native.verify()
        self.recordings.native_vod['stop']()
        with self.assertRaisesRegex(ValueError, 'opname'):
            self.native.verify()

    def test_changed_provider_cannot_play_prepared_credentials(self):
        self.native.prepare(self.item, Mock())
        self.store.set_setting('source', 'https://provider.test/get.php?username=new&password=example')
        with self.assertRaises(ValueError):
            self.native.verify()

    def test_recording_retry_keeps_primary_reserved(self):
        self.recordings.retry_recording = {'slot':'primary'}
        with self.assertRaisesRegex(ValueError, 'Geen vrij kijkaccount'):
            self.native.prepare(self.item, Mock())
        self.assertNotIn('tv-vod', self.streams.external_accounts)
