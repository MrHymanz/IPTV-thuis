import unittest
from mijntv.recovery import SourceRecovery,retry_interval


class SourceRecoveryTests(unittest.TestCase):
    def test_failure_survives_zapping_and_is_not_extended_by_repeated_watchdog_events(self):
        policy=SourceRecovery();sources=[{'id':'a'},{'id':'b'}]
        self.assertTrue(policy.failed('channel','a',1,100))
        self.assertFalse(policy.failed('channel','a',1,110))
        self.assertEqual([s['id'] for s in policy.available('channel',sources,150)],['b'])
        self.assertEqual([s['id'] for s in policy.available('other',sources,150)],['a','b'])
        self.assertEqual(policy.next_available('channel',[sources[0]],150),220)
        self.assertIn(sources[0],policy.available('channel',sources,220))

    def test_repeated_failures_back_off_but_verified_healthy_source_can_recover(self):
        policy=SourceRecovery()
        policy.failed('channel','a',1,100);policy.failed('channel','a',2,221)
        self.assertEqual(policy.next_available('channel',[{'id':'a'}],221),461)
        policy.healthy('channel','a')
        self.assertEqual(policy.available('channel',[{'id':'a'}],222),[{'id':'a'}])
        for serial in range(1000):policy.failed('channel',str(serial),serial,300)
        self.assertEqual(len(policy.failures),512)

    def test_only_confirmed_closed_inputs_get_fast_retries(self):
        self.assertEqual(retry_interval('eof'),5)
        self.assertEqual(retry_interval('error'),5)
        self.assertEqual(retry_interval('disconnected'),5)
        self.assertEqual(retry_interval('stalled'),60)
        self.assertEqual(retry_interval('black_picture'),60)
        self.assertEqual(retry_interval('stalled',{'core-idle':True,'demuxer-cache-state':{'eof':True}}),5)

    def test_buffered_clock_stall_requires_audio_and_current_nonblack_picture(self):
        from mijntv.recovery import buffered_audio_stall
        values={'time-pos':26,'audio-pts':44,'video-black':False,'video-checked-at':98,
                'pause':False,'core-idle':False,'paused-for-cache':False,'seeking':False,
                'current-ao':'alsa','audio-out-params/samplerate':44100,
                'demuxer-cache-state':{'eof':False,'underrun':False,'cache-duration':24,'raw-input-rate':97620}}
        self.assertTrue(buffered_audio_stall(values,100))
        for change in ({'audio-pts':26},{'video-black':True},{'video-checked-at':50},{'paused-for-cache':True}):
            self.assertFalse(buffered_audio_stall(dict(values,**change),100))
        for change in ({'eof':True},{'underrun':True},{'cache-duration':1},{'raw-input-rate':0}):
            self.assertFalse(buffered_audio_stall(dict(values,**{'demuxer-cache-state':dict(values['demuxer-cache-state'],**change)}),100))

    def test_local_reopen_budget_is_bounded_and_expires(self):
        policy=SourceRecovery()
        self.assertTrue(policy.retry_player('favorite','primary',0))
        self.assertFalse(policy.retry_player('favorite','primary',50))
        self.assertTrue(policy.retry_player('favorite','backup',60))
        self.assertTrue(policy.retry_player('favorite','primary',600))
