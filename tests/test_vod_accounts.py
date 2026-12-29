import json
import unittest
from unittest.mock import Mock, patch

from mijntv.vod_accounts import VODAccounts, SelectedBackupVOD
from mijntv.library import Library
from mijntv.mobile import MobilePlayback
from mijntv.recordings import Recordings
from mijntv.streams import StreamHub, RecordingConflict
from mijntv.search import UnifiedSearch
from mijntv.tv_vod import NativeVOD
from mijntv.catalog_management import CatalogManagement
from types import SimpleNamespace
from tests import test_vod_backup as fixtures
from tests.test_mobile import FakeProcess


class AccountCatalogueTests(unittest.TestCase):
    def setUp(self):
        fixture=fixtures.BackupMatchTests('runTest');fixture.setUp();self.addCleanup(fixture.doCleanups)
        self.fixture=fixture;self.store=fixture.store
        fixture.movies.append({'stream_id':'7','name':'Backup Only Film (2025)','year':'2025','imdb_id':'tt7654321',
                               'category_id':'b','container_extension':'mkv'})
        fixture.series.append({'series_id':'7','name':'Backup Only Series (2025)','year':'2025','tmdb_id':'7777','category_id':'b'})
        original=fixture.response
        def response(config,action,**params):
            if action=='get_vod_info' and params.get('vod_id')=='7':
                return {'info':{'releasedate':'2025-01-01','imdb_id':'tt7654321','duration_secs':6480},
                        'movie_data':{'container_extension':'mkv'}}
            if action=='get_series_info' and params.get('series_id')=='7':
                return {'info':{'releaseDate':'2025-01-01','tmdb_id':'7777'},'episodes':{'1':[
                    {'id':'100','season':1,'episode_num':1,'title':'Backup begin'},
                    {'id':'101','season':1,'episode_num':2,'title':'Backup vervolg'}]}}
            return original(config,action,**params)
        fixture.matches.catalog.provider.request.side_effect=response
        with self.store.connect() as db:
            db.execute('DELETE FROM vod_meta WHERE signature=?',(fixture.configuration[2],))
        fixture.matches.catalog._refresh(fixture.configuration,'movie')
        fixture.matches.catalog._refresh(fixture.configuration,'series')
        self.vod=VODAccounts(fixture.primary,SelectedBackupVOD(self.store,fixture.matches.catalog.provider))
        self.addCleanup(self.vod.backup.close)
        self.vod.backup.start_sync=Mock()
        self.recordings=Mock();self.recordings.list.return_value=[]
        self.library=Library(self.store,self.vod,self.recordings,Mock())
        self.signature=fixture.configuration[2][:16]

    def enable(self, movies=True, series=True):
        self.store.set_setting('mobile_vod_selection:'+self.fixture.configuration[2],
                               json.dumps({'movie':['b'] if movies else [],'series':['b'] if series else []}))

    def test_backup_groups_are_separate_and_opt_in_without_changing_primary(self):
        settings=self.vod.settings()
        self.assertTrue(settings['backup']['available'])
        self.assertFalse(any(c['enabled'] for k in settings['backup']['kinds'].values() for c in k['categories']))
        self.assertFalse(any(i['id'].startswith('backup:') for i in self.vod.catalog('movie')['items']))
        self.vod.save_selection({'movie':['1'],'series':['1'],'backup':{'movie':['b'],'series':[]}})
        self.assertEqual(self.vod.primary.selection('movie'),['1'])
        self.assertEqual(self.vod.backup.selection('movie'),['b'])
        self.assertEqual(self.vod.backup.selection('series'),[])

    def test_catalogue_merges_groups_deduplicates_and_preserves_colliding_ids(self):
        self.enable()
        page=self.vod.catalog('movie')
        items={i['id']:i for i in page['items']}
        self.assertIn('7',items);self.assertIn('backup:7',items)
        self.assertNotIn('backup:900',items)
        self.assertEqual(items['7']['variants_count'],2)
        self.assertEqual(items['backup:7']['signature'],self.signature)
        self.assertTrue(any(c['name'].startswith('Backup · ') for c in page['categories']))
        self.assertEqual([i['id'] for i in self.vod.catalog('movie',category='backup:b')['items']],['backup:7','backup:900'])
        for secret in ['backup-private','backup.test','test-secret']:
            self.assertNotIn(secret,json.dumps(page))

    def test_backup_only_playback_details_and_artwork_use_the_right_account(self):
        with self.assertRaises(ValueError):self.vod.detail('movie','backup:7')
        self.enable()
        playback=self.vod.playback('movie','backup:7',self.signature)
        self.assertIn('/movie/other/backup-private/7.mkv',playback['url'])
        self.assertEqual(playback['account_role'],'backup')
        self.assertEqual(playback['source_id'],'backup:7')
        series=self.vod.detail('series','backup:7')
        self.assertEqual(series['episodes'][0]['id'],'backup:100')
        self.assertEqual(series['signature'],self.signature)
        with self.assertRaises(ValueError):self.vod.playback('movie','backup:7',self.vod.configuration()[2][:16])

    def test_watchlist_resume_next_episode_and_search_include_backup_titles(self):
        self.enable();self.vod.detail('series','backup:7')
        self.library.save({'kind':'series','id':'backup:7','signature':self.signature,'saved':True})
        player={'token':'backup-session','kind':'episode','id':'backup:100','initial_position':0,'duration':1000}
        self.library.bind(player)
        self.assertEqual(player['next_episode']['episode']['id'],'backup:101')
        self.library.progress({'token':'backup-session','sequence':1,'position':120,'duration':1000})
        state=self.library.snapshot()
        self.assertEqual(state['saved'][0]['id'],'backup:7')
        self.assertEqual(state['history'][0]['episode']['id'],'backup:100')
        self.assertEqual(state['positions'][self.signature+'-episode-backup:100']['position'],120)
        search=UnifiedSearch(self.store,self.vod,self.recordings).search('Backup Only')
        self.assertEqual(search['groups']['movie'][0]['id'],'backup:7')
        self.enable(False,False)
        self.assertEqual(self.library.snapshot()['history'],[])
        self.assertEqual(self.library.snapshot()['saved'],[])

    def test_mobile_reserves_backup_and_never_uses_primary_for_backup_only_title(self):
        self.enable()
        hub=StreamHub(self.store);recordings=Recordings(self.store,hub)
        mobile=MobilePlayback(self.store,recordings,hub,self.vod)
        try:
            with patch('mijntv.mobile.shutil.which',return_value='/usr/bin/ffmpeg'), \
                 patch('mijntv.mobile.subprocess.Popen',side_effect=FakeProcess):
                state=mobile.start({'kind':'movie','id':'backup:7','signature':self.signature})
                self.assertEqual(state['account_role'],'backup')
                self.assertEqual(hub.mobile['key'],hub.account_key('backup'))
                mobile.stop(state['token'])
                with patch.object(hub,'occupied_accounts',return_value={hub.account_key('backup')}):
                    with self.assertRaises(RecordingConflict):mobile.start({'kind':'movie','id':'backup:7','signature':self.signature})
        finally:
            mobile.close();recordings.close();hub.close()

    def test_native_tv_and_source_management_route_backup_ids_to_backup(self):
        self.enable()
        recordings=Mock();services=SimpleNamespace(vod=self.vod,recordings=recordings,library=self.library,mobile=Mock())
        native=NativeVOD(services)
        state=native.prepare({'kind':'movie','id':'backup:7','signature':self.signature},Mock(),position=23)
        self.assertEqual(state['role'],'backup')
        recordings.reserve_native_vod.assert_called_once()
        self.assertEqual(recordings.reserve_native_vod.call_args.args[0],'backup')
        services.mobile.vod_backups.playback.assert_not_called()
        native.verify();native.close()
        manager=CatalogManagement(self.vod,Mock(),Mock());self.addCleanup(manager.close)
        self.assertEqual(manager.sources('movie','backup:7')['items'][0]['id'],'backup:7')
        self.assertEqual(manager.series_status('backup:7',compare=False)['signature'],self.signature)

    def test_backup_account_change_hides_old_titles_and_preserves_primary_progress(self):
        self.enable()
        self.library.save({'kind':'movie','id':'7','signature':self.vod.configuration()[2][:16],'saved':True})
        self.library.save({'kind':'movie','id':'backup:7','signature':self.signature,'saved':True})
        self.assertEqual(len(self.library.snapshot()['saved']),2)
        self.store.set_setting('backup_source','https://new.test/get.php?username=new&password=new-private')
        self.assertEqual([x['id'] for x in self.library.snapshot()['saved']],['7'])
        with self.assertRaises(ValueError):self.vod.playback('movie','backup:7',self.signature)

    def test_yearless_titles_with_same_provider_id_are_not_merged_across_accounts(self):
        self.enable()
        with self.store.connect() as db:
            for scope,title in [(self.vod.configuration()[2],'Unknown Primary'),(self.fixture.configuration[2],'Unknown Backup')]:
                row=db.execute("SELECT data FROM vod_items WHERE signature=? AND kind='movie' AND id='7'",(scope,)).fetchone()
                data=json.loads(row[0]);data.update(title=title,year='',imdb_id='',tmdb_id='')
                db.execute("UPDATE vod_items SET title=?,data=? WHERE signature=? AND kind='movie' AND id='7'",(title,json.dumps(data),scope))
                db.execute("DELETE FROM vod_discovery WHERE signature=? AND kind='movie' AND id='7'",(scope,))
        items={i['id']:i for i in self.vod.catalog('movie')['items']}
        self.assertIn('7',items);self.assertIn('backup:7',items)
        self.assertEqual(items['7']['variants_count'],1)
        self.assertEqual(items['backup:7']['variants_count'],1)

    def test_identical_account_cannot_overwrite_primary_selection(self):
        self.store.set_setting('backup_source',self.store.setting('source'))
        self.store.set_setting('mobile_vod_selection:'+self.vod.configuration()[2],json.dumps({'movie':['1'],'series':['1']}))
        self.assertFalse(self.vod.settings()['backup']['available'])
        with self.assertRaises(ValueError):
            self.vod.save_selection({'movie':['1'],'series':['1'],'backup':{'movie':[],'series':[]}})
        self.assertEqual(self.vod.primary.selection('movie'),['1'])

    def test_backup_only_selection_has_no_misleading_empty_primary_notice(self):
        self.enable()
        self.store.set_setting('mobile_vod_selection:'+self.vod.configuration()[2],json.dumps({'movie':[],'series':[]}))
        page=self.vod.catalog('movie')
        self.assertTrue(page['items'])
        self.assertTrue(all(i['id'].startswith('backup:') for i in page['items']))
        self.assertNotIn('Er zijn nog geen categorieën vrijgegeven',page['notice'])
