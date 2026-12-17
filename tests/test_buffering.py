import unittest
from mijntv.buffering import BufferHealth


def snapshot(now,bad=False,cache=None):
    return {'time-pos':now,'pause':False,'seeking':False,'core-idle':False,'paused-for-cache':False,
            'video-black':False,'video-checked-at':now,
            'demuxer-cache-state':{'underrun':bad,'cache-duration':cache if cache is not None else 0 if bad else 8,'eof':False}}


class BufferHealthTests(unittest.TestCase):
    def test_many_sources_share_one_minute_instead_of_one_minute_each(self):
        health=BufferHealth();source=0;events=[]
        for tick in range(125):
            now=tick/2
            action=health.observe('npo1',{'id':str(source)},source,snapshot(now,True),now)
            if action:
                events.append((now,action))
                if action=='backup':break
                source+=1
        self.assertEqual(events[-1][1],'backup')
        self.assertLessEqual(events[-1][0],61)
        self.assertGreaterEqual(len(events),3)

    def test_trial_startup_is_inside_the_original_budget(self):
        health=BufferHealth();changed=None
        for tick in range(140):
            now=tick/2
            action=health.observe('npo1',{'id':'second' if changed else 'first'},int(bool(changed)),snapshot(now,True),now,loading=changed is not None)
            if action=='alternative':changed=now
            if action=='backup':
                self.assertLessEqual(now,61);return
        self.fail('No account escalation within the shared minute')

    def test_one_hiccup_and_user_pause_do_not_switch(self):
        health=BufferHealth()
        for tick in range(160):
            now=tick/2;values=snapshot(now,tick==36)
            if now>50:values['pause']=True
            self.assertIsNone(health.observe('npo1',{'id':'one'},0,values,now))
        self.assertIsNone(health.incident)

    def test_startup_noise_plus_one_later_hiccup_is_not_recurring_failure(self):
        health=BufferHealth()
        for tick in range(150):
            now=tick/2
            self.assertIsNone(health.observe('npo1',{'id':'one'},0,snapshot(now,now<3 or now==35),now))

    def test_recurring_underruns_count_even_without_full_cache_pause(self):
        health=BufferHealth();actions=[]
        for tick in range(90):
            now=tick/2
            action=health.observe('npo1',{'id':'one'},0,snapshot(now,now in (17,21,25)),now)
            if action:actions.append((now,action))
        self.assertEqual(actions,[(25,'alternative')])

    def test_good_trial_can_keep_playing_but_is_not_preferred_prematurely(self):
        health=BufferHealth();changed=None
        for tick in range(190):
            now=tick/2
            action=health.observe('npo1',{'id':'better' if changed else 'bad'},int(bool(changed)),snapshot(now,changed is None),now)
            if action=='alternative':changed=now
            self.assertNotEqual(action,'backup')
            if changed and now-changed<60:self.assertFalse(health.can_remember(now))
        self.assertTrue(health.can_remember(95))
        self.assertIsNone(health.incident)

    def test_relapse_during_validation_does_not_get_another_minute(self):
        health=BufferHealth();changed=None
        for tick in range(135):
            now=tick/2
            bad=changed is None or now>=66
            action=health.observe('npo1',{'id':'trial' if changed else 'bad'},int(bool(changed)),snapshot(now,bad),now)
            if action=='alternative':changed=now
            if now==66:self.assertEqual(action,'backup')

    def test_reports_keep_each_source_separate_and_exclude_paused_time(self):
        health=BufferHealth()
        for tick in range(70):
            now=tick/2;source='a' if now<17 else 'b'
            health.observe('channel',{'id':source},int(source=='b'),snapshot(now,now<10),now)
        reports=health.drain()
        self.assertEqual({r['source_id'] for r in reports},{'a','b'})
        self.assertGreater(sum(r['buffer_seconds'] for r in reports if r['source_id']=='a'),0)
        self.assertEqual(sum(r['buffer_seconds'] for r in reports if r['source_id']=='b'),0)
