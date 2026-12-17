import json
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
import tempfile
import unittest
from mijntv.store import Store
from mijntv.reliability import Reliability, account_key


class ReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=Store(self.temp.name)
        self.store.set_setting('source','https://one/get.php?username=a&password=secret')
        self.store.set_setting('backup_source','https://two/get.php?username=b&password=private')
        self.quality=Reliability(self.store,start=False);self.addCleanup(self.quality.close)
        self.path=Path(self.temp.name)/'stream-diagnostics.log'
        self.day=datetime.now(ZoneInfo('Europe/Amsterdam')).date().isoformat()

    def write(self, text,mode='a'):
        with self.path.open(mode) as f:f.write(text)

    def sample(self,time,buffer=False):
        return f'{self.day} 18:{time},000 INFO stream_sample channel_index=0 snapshot='+repr({'paused-for-cache':buffer,'video-black':False})+'\n'

    def test_import_survives_rotation_and_restart_without_double_counting(self):
        self.write(f'{self.day} 18:00:00,000 INFO stream_start channel_index=0\n'+
                   f'{self.day} 18:00:03,000 INFO stream_first_data account=primary channel_id=npo1\n'+
                   self.sample('00:15',True)+self.sample('00:30'))
        self.quality.scan();self.quality.scan()
        rows=self.quality.status(90)['accounts'];self.assertEqual(rows[0]['watch_seconds'],15)
        self.assertEqual(rows[0]['buffer_seconds'],15);self.assertEqual(rows[0]['average_startup_seconds'],3)
        self.path.rename(self.path.with_name('stream-diagnostics.log.'+self.day))
        self.write(self.sample('00:45'))
        reopened=Reliability(self.store,start=False);self.addCleanup(reopened.close);reopened.scan()
        self.assertEqual(reopened.status(90)['accounts'][0]['watch_seconds'],30)

    def test_faults_follow_account_and_explicit_identity_survives_role_swap(self):
        primary=account_key(self.store,'primary');backup=account_key(self.store,'backup')
        self.write(f'{self.day} 18:00:00,000 INFO stream_first_data account=primary channel_id=npo1\n'+
                   self.sample('00:15')+self.sample('00:30')+
                   f'{self.day} 18:00:31,000 INFO stream_fault reason=stalled channel_index=0\n'+
                   f'{self.day} 18:00:32,000 INFO stream_fallback source_id=backup:123\n'+
                   self.sample('00:45')+self.sample('01:00'))
        self.quality.scan();rows={r['account']:r for r in self.quality.status(90)['accounts']}
        self.assertEqual(rows['primary']['faults'],1);self.assertEqual(rows['primary']['switches'],1)
        self.assertEqual(rows['backup']['faults'],0)
        self.assertEqual(rows['backup']['watch_seconds'],15)
        source=self.store.setting('source');self.store.set_setting('source',self.store.setting('backup_source'));self.store.set_setting('backup_source',source)
        self.write(f'{self.day} 18:01:15,000 INFO stream_sample account=backup account_key={primary} channel_id=npo1 snapshot='+repr({'paused-for-cache':False})+'\n')
        self.quality.scan()
        rows={r['identity']:r for r in self.quality.status(90)['accounts']}
        self.assertEqual(rows[primary[:10]]['account'],'backup');self.assertEqual(rows[backup[:10]]['account'],'primary')
        self.assertNotIn('secret',json.dumps(self.quality.status(90)))

    def test_background_probe_does_not_change_live_tv_account(self):
        self.write(f'{self.day} 18:00:00,000 INFO stream_first_data account=backup channel_id=npo1\n'+
                   self.sample('00:15')+
                   f'{self.day} 18:00:20,000 INFO stream_first_data account=primary channel_id=npo1 diagnostic_probe=True\n'+
                   self.sample('00:30'))
        self.quality.scan();rows=self.quality.status(90)['accounts']
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['account'],'backup')
        self.assertEqual(rows[0]['watch_seconds'],15)

    def test_audio_policy_rejections_are_not_counted_as_instability(self):
        self.write(f'{self.day} 18:00:00,000 INFO stream_first_data account=primary channel_id=npo1\n'+
                   self.sample('00:15')+self.sample('00:30')+
                   f'{self.day} 18:00:31,000 INFO stream_policy_rejected reason=spoken_subtitles channel_index=0\n'+
                   f'{self.day} 18:00:32,000 INFO stream_policy_fallback source_id=backup:123\n')
        self.quality.scan();account=self.quality.status(90)['accounts'][0]
        self.assertEqual(account['faults'],0);self.assertEqual(account['switches'],0)

    def test_missing_or_malformed_samples_do_not_invent_hours_or_faults(self):
        self.write(f'{self.day} 18:00:00,000 INFO stream_first_data account=primary channel_id=npo1\n'+
                   self.sample('00:15')+self.sample('05:00')+
                   f'{self.day} 18:05:01,000 INFO player_error category=player\n'+
                   f'{self.day} 18:05:02,000 INFO stream_sample snapshot=bad\n')
        self.quality.scan();rows=self.quality.status(90)['accounts']
        self.assertEqual(rows,[])

    def test_source_buffer_metrics_are_incremental_separate_and_private(self):
        self.store.manual('NPO 1','https://example.test/one')
        channel=self.store.favorites()[0]['id']
        for source,bad in (('one',5),('two',0)):
            metrics={'watch_seconds':15,'buffer_seconds':bad,'underruns':int(bool(bad)),'switches':int(bool(bad))}
            self.write(f'{self.day} 18:00:15,000 INFO stream_buffer_health account=primary channel_id={channel} source_id={source} metrics='+repr(metrics)+'\n')
        self.quality.scan();self.quality.scan()
        sources=self.quality.status(90)['sources']
        self.assertEqual(len(sources),2)
        self.assertEqual(sum(r['watch_seconds'] for r in sources),30)
        self.assertEqual(sum(r['buffer_seconds'] for r in sources),5)
        self.assertEqual(sum(r['switches'] for r in sources),1)
        self.assertEqual({r['channel'] for r in sources},{'NPO 1'})
        self.assertNotIn('secret',json.dumps(sources))
        reopened=Reliability(self.store,start=False);self.addCleanup(reopened.close);reopened.scan()
        self.assertEqual(sum(r['watch_seconds'] for r in reopened.status(90)['sources']),30)

    def test_malformed_buffer_metrics_do_not_invent_source_quality(self):
        metrics={'watch_seconds':2,'buffer_seconds':999,'underruns':1,'switches':1}
        self.write(f'{self.day} 18:00:15,000 INFO stream_buffer_health account=primary channel_id=npo1 source_id=one metrics='+repr(metrics)+'\n')
        self.quality.scan()
        self.assertEqual(self.quality.status(90)['sources'],[])
