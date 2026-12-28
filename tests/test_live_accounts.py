import io
import tempfile
import threading
import unittest
from unittest.mock import Mock,patch
from mijntv.store import Store
from mijntv.backup import BackupAccount
from mijntv.live_accounts import preferred,save
from mijntv.buffering import BufferHealth
from mijntv.failback import PrimaryReturn,PrimaryProbe
from concurrent.futures import Future


class LiveAccountPreferenceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=Store(self.temp.name)
        self.original='https://original.test/get.php?username=one&password=private'
        self.extra='https://extra.test/get.php?username=two&password=private'
        self.store.import_playlist('#EXTM3U\n#EXTINF:-1 tvg-id="npo1.nl",NL| NPO 1 HD\nhttps://original.test/live/one/private/1.ts\n',self.original)
        self.favorite=self.store.catalog()['items'][0]['id'];self.store.add_favorite(self.favorite)
        with patch('mijntv.backup.live_playlist',return_value=io.StringIO('#EXTM3U\n#EXTINF:-1 tvg-id="npo1.nl",NL| NPO 1 HD\nhttps://extra.test/live/two/private/1.ts\n')):
            self.backup=BackupAccount(self.store);self.backup.save(self.extra)

    def test_explicit_live_preference_keeps_catalogue_identity_and_favorites(self):
        before=[(f['id'],f['label'],f['position']) for f in self.store.favorites()]
        save(self.store,'backup')
        self.assertEqual(preferred(self.store),'backup')
        item=self.store.favorites(playback=True)[0]
        self.assertEqual(item['sources'][0]['account'],'backup')
        self.store.remember_source(item['id'],item['sources'][0]['id'])
        self.assertEqual(self.backup.status()['preferred'],'backup')
        self.assertEqual(self.store.setting('source'),self.original)
        self.assertEqual(self.store.setting('backup_source'),self.extra)
        self.assertEqual(before,[(f['id'],f['label'],f['position']) for f in self.store.favorites()])
        save(self.store,'primary')
        self.assertEqual(self.store.favorites(playback=True)[0]['sources'][0]['account'],'primary')

    def test_missing_extra_favorite_still_uses_original_account(self):
        identifier=self.store.manual('Other channel','https://original.test/other')
        save(self.store,'backup')
        favorite=next(f for f in self.store.favorites(playback=True) if f['id']==identifier)
        self.assertEqual(favorite['sources'][0]['account'],'primary')

    def test_no_backup_preference_without_an_available_account(self):
        self.backup.save('')
        with self.assertRaises(ValueError):save(self.store,'backup')
        self.assertEqual(preferred(self.store),'primary')
        self.assertEqual(self.store.setting('live_preferred_account'),'')

    def test_hourly_return_targets_extra_account_without_stealing_it(self):
        hub=Mock();hub.mobile=None;hub.occupied_accounts.return_value=set();hub.account_key.side_effect=lambda role:role+'-login'
        manager=PrimaryReturn(hub);self.addCleanup(manager.close)
        manager.executor.shutdown(wait=False);manager.executor=Mock()
        future=Future();manager.executor.submit.return_value=future
        manager.preferred='backup'
        channel={'id':'one'};old={'id':'old','account':'primary'};new={'id':'new','account':'backup'}
        manager.started(channel,old,100)
        with patch('mijntv.failback.PrimaryProbe') as probe:
            self.assertIsNone(manager.poll(channel,[old,new],'old',3699))
            manager.poll(channel,[old,new],'old',3700)
            self.assertEqual(probe.call_args.args[2],new)
        hub.account_key.assert_called_with('backup')
        future.set_result(True)
        self.assertEqual(manager.poll(channel,[old,new],'old',3765),new)
        hub.lock=threading.RLock();hub.occupied_accounts.return_value={'backup-login'}
        candidate=PrimaryProbe(hub,channel,new)
        self.assertFalse(candidate.run());hub.acquire.assert_not_called()

    def test_buffer_budget_and_reports_follow_preferred_extra_account(self):
        health=BufferHealth();health.preferred='backup'
        for tick in range(125):
            now=tick/2
            sample={'time-pos':now,'pause':False,'seeking':False,'core-idle':False,'paused-for-cache':True,
                    'demuxer-cache-state':{'underrun':True,'cache-duration':0}}
            action=health.observe('one',{'id':'new','account':'backup'},0,sample,now)
            if action=='backup':break
        else:self.fail('No account escalation within one shared minute')
        self.assertLessEqual(now,61)
        self.assertTrue(all(report['account']=='backup' for report in health.drain()))
