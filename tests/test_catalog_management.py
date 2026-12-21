import json
import queue
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
import test_vod as vod_fixture
from mijntv.catalog_management import CatalogManagement
from mijntv.search import UnifiedSearch


class CatalogManagementTests(unittest.TestCase):
    def setUp(self):
        self.fixture=vod_fixture.VODTests('runTest');self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.vod,self.store=self.fixture.vod,self.fixture.store
        self.fixture.movies[0].update(name='South Park Film (1999)',year='1999')
        self.fixture.series[0].update(name='South Park (1997)',year='1997',tmdb_id='2190')
        self.vod.catalog('movie');self.vod.catalog('series');self.vod.detail('series','7')
        self.streams=SimpleNamespace(lock=threading.RLock(),account_key=lambda role:role,occupied_accounts=Mock(return_value=set()),slots={},feeds={},acquire=Mock())
        self.artwork=Mock()
        self.manager=CatalogManagement(self.vod,self.streams,self.artwork);self.addCleanup(self.manager.close)

    def test_source_history_and_blocked_parent_apply_to_episode_playback(self):
        self.vod.source_result('episode','100',False)
        source=self.manager.sources('series','7')['items'][0]
        self.assertEqual(source['failures'],1);self.assertGreater(source['last_failure'],0)
        self.vod.block_source('series','7',True)
        self.assertTrue(self.manager.sources('series','7')['items'][0]['blocked'])
        with self.assertRaisesRegex(ValueError,'Geen andere bron'):
            self.vod.playback('episode','100',self.vod.configuration()[2][:16])
        self.vod.block_source('series','7',False)
        self.assertTrue(self.vod.playback('episode','100',self.vod.configuration()[2][:16])['url'].endswith('/100.mp4'))

    def test_probe_never_preempts_occupied_account(self):
        self.streams.occupied_accounts.return_value={'primary'}
        with self.assertRaisesRegex(ValueError,'in gebruik'):self.manager.probe('movie','7')
        self.streams.acquire.assert_not_called()

    def test_reachability_does_not_claim_confirmed_playback(self):
        data=queue.Queue();data.put(b'video-header')
        feed=Mock();feed.token='test';feed.subscribe.return_value=data
        def acquire(*args):self.streams.slots['primary-check']=feed;self.streams.feeds['test']=feed;return feed
        self.streams.acquire.side_effect=acquire
        self.manager._probe('movie','7',self.vod.configuration())
        self.assertEqual(self.manager.job['state'],'done')
        self.assertNotIn('primary-check',self.streams.slots)
        feed.unsubscribe.assert_called_once_with(data)
        source=self.manager.sources('movie','7')['items'][0]
        self.assertEqual(source['successes'],0);self.assertEqual(source['last_success'],0)
        self.assertTrue(source['last_probe'])

    def test_series_refresh_only_requests_selected_series_and_limits_future_counts(self):
        self.artwork.request.return_value={'seasons':[{'season_number':1,'episode_count':3,'air_date':'2020-01-01'},
            {'season_number':2,'episode_count':8,'air_date':'2026-01-01'}],
            'last_episode_to_air':{'season_number':1,'episode_number':2},'next_episode_to_air':{'season_number':2,'episode_number':1}}
        self.store.set_setting('tmdb_key','test-key')
        self.fixture.calls.clear()
        result=self.manager.series_status('7',refresh=True)
        self.assertTrue(self.fixture.calls)
        self.assertEqual(set(action for action,_ in self.fixture.calls),{'get_series_info'})
        one=next(s for s in result['seasons'] if s['season']==1)
        two=next(s for s in result['seasons'] if s['season']==2)
        self.assertEqual(one['expected'],2);self.assertEqual(one['missing'],0)
        self.assertIsNone(two['expected'])
        self.artwork.request.reset_mock()
        self.manager.series_status('7')
        self.artwork.request.assert_not_called()

    def test_unified_search_covers_cached_sources_without_provider_requests_or_secrets(self):
        self.store.manual('South Park kanaal','https://example.test/live')
        channel=self.store.favorites()[0]['id']
        import time
        now=int(time.time());signature=self.vod.configuration()[2]
        with self.store.connect() as db:
            db.execute('INSERT OR REPLACE INTO favorite_epg VALUES (?,?)',(channel,'sp'))
            db.execute('INSERT INTO epg_programmes VALUES (?,?,?,?)',('sp',now,now+3600,'South Park'))
            db.execute('INSERT INTO catchup_sources VALUES (?,?,?,?,?)',(signature,'55','Channel','sp',7))
            db.execute('INSERT INTO catchup_programmes VALUES (?,?,?,?,?,?,?)',(signature,channel,'55',now-7200,now-3600,'South Park','Description'))
        recordings=Mock();recordings.list.return_value=[dict(id='saved',title='South Park',channel='Channel',start=now-7200,end=now-3600,state='completed',playable=True)]
        self.vod.provider.request=Mock(side_effect=AssertionError('No provider call permitted'))
        result=UnifiedSearch(self.store,self.vod,recordings).search('South Park')
        self.assertTrue(all(result['groups'][k] for k in ('live','guide','archive','movie','series','recording')))
        serialized=json.dumps(result)
        self.assertNotIn('secret',serialized);self.assertNotIn('provider.test',serialized)
        self.store.set_setting('mobile_vod_selection:'+signature,json.dumps({'movie':[],'series':[]}))
        hidden=UnifiedSearch(self.store,self.vod,recordings).search('South Park')
        self.assertFalse(hidden['groups']['movie']);self.assertFalse(hidden['groups']['series'])
