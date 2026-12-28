import importlib
import sqlite3
import queue
import sys
from types import ModuleType
import unittest
from unittest.mock import Mock, patch
try:
    from mijntv.tv import TV
except ModuleNotFoundError as error:
    if error.name != 'tkinter': raise
    with patch.dict(sys.modules, {'tkinter':ModuleType('tkinter')}):
        TV=importlib.import_module('mijntv.tv').TV

class RecoveryTests(unittest.TestCase):
    def test_source_policy_honors_extra_account_preference_after_zap_or_restart(self):
        tv=self.tv;tv.live_preferred_account='backup'
        sources=[{'id':'original','account':'primary'},{'id':'extra','account':'backup'}]
        policy=tv.recovery_policy()
        self.assertEqual(policy.available('favorite',sources,0)[0]['id'],'extra')
        policy.failed('favorite','extra',1,0)
        self.assertEqual(policy.available('favorite',sources,1)[0]['id'],'original')
        tv.live_preferred_account='primary'
        self.assertEqual(tv.recovery_policy().available('favorite',sources,1000)[0]['id'],'original')

    def test_busy_preference_write_keeps_polling_and_hides_expired_banner(self):
        tv=self.tv
        tv.root=Mock();tv.banner=Mock();tv.store=Mock();tv.store.setting.return_value=''
        tv.store.remember_source.side_effect=sqlite3.OperationalError('database is locked')
        tv.channels=[{'id':'favorite','sources':[{'id':'primary'},{'id':'backup'}]}]
        tv.active_source_id='backup';tv.source_health=60;tv.source_healthy_since=0
        tv.last_stream_sample=0;tv.message_until=90;tv.loading=False
        tv.player.events=queue.Queue()
        tv.player.snapshot.return_value={'time-pos':100,'video-black':False,'video-checked-at':100,
                                        'pause':False,'core-idle':False,'seeking':False,'paused-for-cache':False,'aid':None}
        with patch('mijntv.tv.time.monotonic',return_value=100): tv.poll_player()
        tv.banner.place_forget.assert_called_once()
        tv.root.after.assert_called_once_with(100,tv.poll_player)
        self.assertIsNone(getattr(tv,'remembered_source',None))
        self.assertEqual(tv.channels[0]['sources'][0]['id'],'primary')
        tv.store.remember_source.side_effect=None
        tv.player.snapshot.return_value.update({'time-pos':120,'video-checked-at':120})
        with patch('mijntv.tv.time.monotonic',return_value=120): tv.poll_player()
        self.assertEqual(tv.remembered_source,('favorite','backup'))

    def test_spoken_source_is_persistently_excluded_before_retry(self):
        tv=self.tv;tv.active_source_id='spoken'
        tv.channels=[{'id':'favorite','sources':[{'id':'spoken','account':'primary'},{'id':'normal','account':'primary'}]}]
        tv.recover_stream=Mock()
        tv.reject_spoken_source()
        tv.store.block_source.assert_called_once_with('spoken')
        self.assertEqual([s['id'] for s in tv.channels[0]['sources']],['normal'])
        tv.recover_stream.assert_called_once_with('spoken_subtitles')

    def test_no_normal_source_stops_instead_of_reopening_forbidden_source(self):
        tv=self.tv;tv.active_source_id='spoken';tv.loading=True
        tv.channels=[{'id':'favorite','sources':[{'id':'spoken','account':'backup'}]}]
        tv.recover_stream=Mock()
        tv.reject_spoken_source()
        tv.player.stop.assert_called_once();tv.recover_stream.assert_not_called()
        self.assertFalse(tv.loading)
        tv.show_error.assert_called_once()

    def test_pinned_recording_is_preserved_when_its_audio_is_spoken_only(self):
        tv=self.tv;tv.active_source_id='spoken';tv.loading=True
        tv.channels=[{'id':'favorite','sources':[{'id':'spoken','account':'primary'},{'id':'normal','account':'backup'}]}]
        tv.recordings=Mock();tv.recordings.required_channel.return_value={'id':'favorite'}
        tv.recover_stream=Mock()
        tv.reject_spoken_source()
        tv.recover_stream.assert_not_called();tv.player.stop.assert_not_called()
        tv.recordings.stop_view.assert_not_called()
        self.assertIn('opnamebron',tv.show_error.call_args.args[0])

    def test_spoken_track_recovery_prefers_another_primary_variant(self):
        tv=self.tv;tv.active_source_id='spoken';tv.tried_sources={'spoken'}
        tv.channels=[{'id':'favorite','sources':[{'id':'normal','account':'primary'},{'id':'backup','account':'backup'}]}]
        tv.recover_stream('spoken_subtitles')
        self.assertEqual(tv.active_source_id,'normal')

    def test_unexpected_poll_failure_still_schedules_next_tick(self):
        self.tv.root=Mock();self.tv._poll_player=Mock(side_effect=RuntimeError('temporary failure'))
        with self.assertRaises(RuntimeError): self.tv.poll_player()
        self.tv.root.after.assert_called_once_with(100,self.tv.poll_player)

    def setUp(self):
        self.tv=TV.__new__(TV)
        self.tv.store=Mock();self.tv.store.setting.return_value=''
        self.tv.recordings=None
        self.tv.watching=True;self.tv.playing_recording=None
        self.tv.channels=[{'url':'https://private.example/secret'}];self.tv.selected=0
        self.tv.recovery_attempts=[];self.tv.recovery_pending=None
        self.tv.player=Mock();self.tv.show_error=Mock();self.tv.start_stream=Mock()
        self.tv.epg_notice=Mock()

    def recover(self, now):
        with patch('mijntv.tv.time.monotonic',return_value=now):
            self.tv.recover_stream('stalled',{'time-pos':0})

    def test_expired_backup_is_skipped_even_when_the_screen_has_cached_candidates(self):
        self.tv.channels=[{'id':'favorite','sources':[{'id':'primary','account':'primary'},
            {'id':'backup','account':'backup'},{'id':'variant','account':'primary'}]}]
        self.tv.active_source_id='primary';self.tv.tried_sources={'primary'}
        with patch('mijntv.account_health.usable',side_effect=lambda store,role:role!='backup'):
            self.recover(100)
        self.assertEqual(self.tv.active_source_id,'variant')
        self.tv.start_stream.assert_called_once_with(self.tv.channels[0])

    def test_restart_uses_same_channel_and_closes_old_player(self):
        player=self.tv.player
        self.recover(100)
        player.close.assert_called_once()
        self.tv.start_stream.assert_called_once_with(self.tv.channels[0])
        self.assertEqual(self.tv.recovery_attempts,[100])

    def test_retry_cooldown_and_budget(self):
        self.recover(100);self.recover(110)
        self.assertEqual(self.tv.start_stream.call_count,1)
        self.assertIsNotNone(self.tv.recovery_pending)
        self.recover(160);self.recover(220);self.recover(280)
        self.assertEqual(self.tv.start_stream.call_count,3)
        self.recover(900)
        self.assertEqual(self.tv.start_stream.call_count,4)

    def test_definite_eof_retries_after_five_seconds_instead_of_a_minute(self):
        self.tv.recovery_attempts=[100]
        with patch('mijntv.tv.time.monotonic',return_value=103):self.tv.recover_stream('eof')
        self.tv.start_stream.assert_not_called();self.assertEqual(self.tv.recovery_due,105)
        with patch('mijntv.tv.time.monotonic',return_value=105):self.tv.recover_stream('eof')
        self.tv.start_stream.assert_called_once()

    def test_hard_retry_limit_applies_even_when_another_account_exists(self):
        self.tv.channels[0]['sources']=[{'id':'primary','account':'primary'},{'id':'backup','account':'backup'}]
        self.tv.active_source_id='primary';self.tv.tried_sources={'primary'}
        self.tv.recovery_attempts=[0,60,120,180,240,300,360,420]
        self.recover(480)
        self.tv.start_stream.assert_not_called();self.assertEqual(self.tv.recovery_due,600)

    def test_all_sources_cooling_down_waits_without_starting_a_known_bad_input(self):
        self.tv.channels=[{'id':'channel','sources':[{'id':'a','account':'primary'}]}]
        self.tv.active_source_id='a';self.tv.tried_sources={'a'}
        self.recover(100)
        self.tv.start_stream.assert_not_called();self.assertEqual(self.tv.recovery_due,220)
        self.assertEqual(self.tv.recovery_attempts,[])
        with patch('mijntv.tv.time.monotonic',return_value=220):self.tv.recover_stream('source_cooldown')
        self.tv.start_stream.assert_called_once()

    def test_fallback_advances_without_changing_favorite(self):
        self.tv.channels[0]['sources']=[{'id':'primary','url':'one'},
                                        {'id':'backup','url':'two','group_name':'4K'},
                                        {'id':'third','url':'three','group_name':'HD'}]
        self.tv.active_source_id='primary';self.tv.tried_sources={'primary'}
        self.recover(100)
        self.assertEqual(self.tv.active_source_id,'backup')
        self.assertEqual(self.tv.selected,0)
        self.tv.tried_sources.add('backup')
        self.recover(160)
        self.assertEqual(self.tv.active_source_id,'third')

    def test_reversed_live_preference_tries_extra_variants_then_original_account(self):
        tv=self.tv;tv.live_preferred_account='backup';tv.active_source_id='new1';tv.tried_sources={'new1'}
        tv.channels=[{'id':'favorite','sources':[{'id':'new1','account':'backup'},{'id':'new2','account':'backup'},
                     {'id':'old','account':'primary'}]}]
        with patch('mijntv.tv.time.monotonic',return_value=100):tv.recover_stream('buffering')
        self.assertEqual(tv.active_source_id,'new2')
        with patch('mijntv.tv.time.monotonic',return_value=160):tv.recover_stream('buffer_budget')
        self.assertEqual(tv.active_source_id,'old')

    def test_dns_failure_of_preferred_extra_account_uses_original_directly(self):
        tv=self.tv;tv.live_preferred_account='backup';tv.active_source_id='new1'
        tv.channels=[{'id':'favorite','sources':[{'id':'new1','account':'backup'},{'id':'new2','account':'backup'},
                     {'id':'old','account':'primary'}]}]
        with patch('mijntv.tv.provider_dns_route',return_value=('exhausted',0)):
            tv.recover_stream('eof')
        self.assertEqual(tv.active_source_id,'old')
        tv.start_stream.assert_called_once()

    def test_preference_switch_keeps_channel_and_waits_for_pinned_recording(self):
        tv=self.tv;tv.live_preferred_account='primary';tv.live_preference_pending=False;tv.active_source_id='old'
        tv.channels=[{'id':'favorite','sources':[{'id':'new','account':'backup'},{'id':'old','account':'primary'}]}]
        tv.recordings=Mock();tv.recordings.required_channel.return_value={'id':'favorite'}
        tv.apply_live_preference('backup')
        self.assertEqual(tv.active_source_id,'old');tv.start_stream.assert_not_called()
        self.assertTrue(tv.live_preference_pending)
        tv.recordings.required_channel.return_value=None
        tv.apply_live_preference('backup')
        self.assertEqual(tv.active_source_id,'new')
        tv.start_stream.assert_called_once_with(tv.channels[0])
        self.assertEqual(tv.selected,0);self.assertFalse(tv.live_preference_pending)
        tv.recordings.stop_view.assert_called_once()

    def test_dns_tries_same_source_via_alternate_once_then_switches_account(self):
        import hashlib,json
        tv=self.tv;tv.active_source_id='a';tv.tried_sources={'a'}
        tv.channels=[{'id':'favorite','sources':[{'id':'a','account':'primary'},{'id':'b','account':'primary'},
                     {'id':'backup:one','account':'backup'}]}]
        source='https://primary.test/get.php?username=main&password=private'
        values={'source':source,'backup_source':'http://backup.test/get.php?username=other&password=private',
                'provider_endpoints:primary':json.dumps({'signature':hashlib.sha256(source.encode()).hexdigest(),'urls':['https://alias.test']})}
        tv.store.setting.side_effect=lambda key,*args:values.get(key,'')
        with patch('mijntv.network_evidence.provider_dns_route',return_value=('alternate',1)),patch('mijntv.tv.time.monotonic',return_value=100):
            tv.recover_stream('eof')
        self.assertEqual(tv.active_source_id,'a')
        tv.player.stop_and_wait.assert_called_once()
        tv.store.forget_source.assert_not_called()
        with patch('mijntv.network_evidence.provider_dns_route',return_value=('alternate',1)),patch('mijntv.tv.time.monotonic',return_value=110):
            tv.recover_stream('eof')
        self.assertEqual(tv.active_source_id,'backup:one')
        self.assertEqual(tv.start_stream.call_count,2)

    def test_provider_dns_skips_all_primary_variants_immediately(self):
        for reason in ('eof', 'error', 'stalled', 'buffering', 'buffer_budget'):
            with self.subTest(reason=reason):
                self.setUp()
                tv=self.tv;tv.active_source_id='a';tv.tried_sources={'a'}
                tv.channels=[{'id':'favorite','sources':[{'id':i,'account':'primary'} for i in 'abcde']+
                             [{'id':'backup:one','account':'backup'}]}]
                tv.recovery_attempts=[99]
                with patch('mijntv.tv.provider_dns_failed', return_value=True), patch('mijntv.tv.time.monotonic',return_value=100):
                    tv.recover_stream(reason)
                self.assertEqual(tv.active_source_id,'backup:one')
                tv.start_stream.assert_called_once()
                self.assertIsNone(tv.recovery_pending)

    def test_provider_dns_waits_for_backup_instead_of_trying_primary(self):
        tv=self.tv;tv.active_source_id='a'
        tv.channels=[{'id':'favorite','sources':[{'id':i,'account':'primary'} for i in 'abc']}]
        with patch('mijntv.tv.provider_dns_failed',return_value=True):
            tv.recover_stream('eof')
        tv.start_stream.assert_not_called()
        tv.player.close.assert_not_called()
        self.assertIsNotNone(tv.recovery_pending)

    def test_backup_failure_during_provider_dns_outage_stays_on_backup(self):
        tv=self.tv;tv.active_source_id='backup:a';tv.tried_sources={'backup:a'}
        tv.channels=[{'id':'favorite','sources':[{'id':'primary','account':'primary'},
                     {'id':'backup:a','account':'backup'},{'id':'backup:b','account':'backup'}]}]
        with patch('mijntv.tv.provider_dns_failed',return_value=True):
            tv.recover_stream('eof')
        self.assertEqual(tv.active_source_id,'backup:b')
        tv.start_stream.assert_called_once()

    def test_expired_backup_during_dns_failure_does_not_reopen_primary(self):
        import json
        from mijntv.account_health import signature
        tv=self.tv;tv.active_source_id='primary'
        tv.channels=[{'id':'favorite','sources':[{'id':'primary','account':'primary'},
                     {'id':'backup','account':'backup'}]}]
        account={'signature':signature(tv.store,'backup'),'status':'expired'}
        tv.store.setting.side_effect=lambda key,*args: json.dumps(account) if key=='account_health:backup' else ''
        with patch('mijntv.tv.provider_dns_failed',return_value=True):
            tv.recover_stream('eof')
        tv.start_stream.assert_not_called()

    def test_provider_dns_does_not_override_spoken_audio_policy(self):
        tv=self.tv;tv.active_source_id='spoken'
        tv.channels=[{'id':'favorite','sources':[{'id':'normal','account':'primary'},{'id':'backup','account':'backup'}]}]
        with patch('mijntv.tv.provider_dns_failed',return_value=True):
            tv.recover_stream('spoken_subtitles')
        self.assertEqual(tv.active_source_id,'normal')

    def test_five_buffering_primary_sources_escalate_within_one_shared_minute(self):
        from mijntv.buffering import BufferHealth
        from test_buffering import snapshot
        tv=self.tv;tv.active_source_id='a';tv.tried_sources={'a'}
        tv.channels=[{'id':'favorite','sources':[{'id':i,'account':'primary'} for i in 'abcde']+[{'id':'backup:one','account':'backup'}]}]
        tv.buffer_health=BufferHealth();tv.source_attempt_serial=0
        tv.pending_zap=None;tv.loading=False
        def start(channel):
            tv.source_attempt_serial+=1
            tv.tried_sources.add(tv.active_source_id)
            tv.player=Mock()
        tv.start_stream.side_effect=start
        for tick in range(125):
            now=tick/2
            tv.player.snapshot.return_value=snapshot(now,True)
            with patch('mijntv.tv.time.monotonic',return_value=now),patch('mijntv.tv.logging.getLogger'):
                tv.check_buffer_health()
            if tv.active_source_id=='backup:one':
                self.assertLessEqual(now,61)
                self.assertNotIn('e',tv.tried_sources)
                return
        self.fail('Five primary variants extended the one-minute budget')

    def test_buffering_tries_primary_variant_before_backup_within_shared_budget(self):
        from types import SimpleNamespace
        tv=self.tv
        tv.channels=[{'id':'favorite','sources':[{'id':'a','account':'primary'},{'id':'b','account':'primary'},{'id':'c','account':'primary'},{'id':'backup:one','account':'backup'}]}]
        tv.active_source_id='a';tv.tried_sources={'a'}
        tv.buffer_health=SimpleNamespace(backup_due=lambda now:now>=160,backup_attempted=False)
        with patch('mijntv.tv.time.monotonic',return_value=120):tv.recover_stream('buffering')
        self.assertEqual(tv.active_source_id,'b')
        tv.tried_sources.add('b')
        with patch('mijntv.tv.time.monotonic',return_value=140):tv.recover_stream('buffering')
        self.assertEqual(tv.active_source_id,'c')
        tv.tried_sources.add('c')
        tv.recovery_attempts.append(159)
        with patch('mijntv.tv.time.monotonic',return_value=160):tv.recover_stream('buffer_budget')
        self.assertEqual(tv.active_source_id,'backup:one')
        self.assertIsNone(tv.recovery_pending)

    def test_buffer_budget_does_not_spend_another_minute_on_unchecked_primary_sources(self):
        from types import SimpleNamespace
        tv=self.tv;tv.active_source_id='a';tv.tried_sources={'a'}
        tv.channels=[{'id':'favorite','sources':[{'id':i,'account':'primary'} for i in 'abcde']+[{'id':'backup:x','account':'backup'}]}]
        tv.buffer_health=SimpleNamespace(backup_due=lambda now:True,backup_attempted=False)
        tv.recovery_attempts=list(range(0,480,60))
        with patch('mijntv.tv.time.monotonic',return_value=500):tv.recover_stream('buffer_budget')
        self.assertEqual(tv.active_source_id,'backup:x')

    def test_buffer_source_switch_reuses_responsive_player(self):
        tv=self.tv;tv.active_source_id='a';tv.tried_sources={'a'}
        tv.channels=[{'id':'favorite','sources':[{'id':'a'},{'id':'b'}]}]
        player=tv.player;player.process.poll.return_value=None
        with patch('mijntv.tv.time.monotonic',return_value=100):tv.recover_stream('buffering')
        player.stop_and_wait.assert_called_once()
        player.close.assert_not_called()
        self.assertIs(tv.player,player)
        self.assertEqual(tv.active_source_id,'b')

    def test_unavailable_backup_keeps_current_stream_instead_of_testing_every_primary(self):
        tv=self.tv;tv.active_source_id='a';tv.tried_sources={'a'}
        tv.channels=[{'id':'favorite','sources':[{'id':'a','account':'primary'},{'id':'b','account':'primary'}]}]
        with patch('mijntv.tv.time.monotonic',return_value=100):tv.recover_stream('buffer_budget')
        self.assertEqual(tv.active_source_id,'a')
        tv.start_stream.assert_not_called()
        self.assertEqual(tv.recovery_pending[0],'buffer_budget')

    def test_player_initialization_cannot_extend_the_recovery_minute(self):
        from types import SimpleNamespace
        tv=self.tv;tv.active_source_id='trial';tv.player=None;tv.pending_zap='initializing'
        tv.channels=[{'id':'favorite','sources':[{'id':'trial','account':'primary'},{'id':'backup:one','account':'backup'}]}]
        tv.buffer_health=SimpleNamespace(key=('favorite','old',0,'primary'),backup_due=lambda now:now>=60,
                                         budget_reported=False,backup_attempted=False)
        with patch('mijntv.tv.time.monotonic',return_value=60):
            self.assertTrue(tv.check_buffer_health())
        self.assertEqual(tv.active_source_id,'backup:one')
        self.assertTrue(tv.buffer_health.backup_attempted)

    def test_underflowing_source_is_not_remembered_as_healthy(self):
        tv=self.tv;tv.active_source_id='a'
        tv.channels=[{'id':'favorite','sources':[{'id':'a'}]}]
        for now in (0,15,30,45):
            snapshot={'time-pos':now,'video-black':False,'video-checked-at':now,'pause':False,
                      'core-idle':False,'seeking':False,'paused-for-cache':False,'aid':None,
                      'demuxer-cache-state':{'underrun':True,'cache-duration':0}}
            with patch('mijntv.tv.time.monotonic',return_value=now):tv.remember_healthy_source(snapshot)
        tv.store.remember_source.assert_not_called()

    def test_other_account_is_tried_before_same_provider_variants(self):
        self.tv.channels[0]['sources'] = [
            {'id':'primary','url':'one','account':'primary'},
            {'id':'same-provider','url':'two','account':'primary'},
            {'id':'backup:other','url':'three','account':'backup'}]
        self.tv.active_source_id='primary';self.tv.tried_sources={'primary'}
        self.recover(100)
        self.assertEqual(self.tv.active_source_id,'backup:other')

    def test_new_backup_can_be_tried_after_original_retry_budget_exhausted(self):
        self.tv.channels[0]['sources'] = [
            {'id':'primary','url':'one','account':'primary'},
            {'id':'backup:other','url':'two','account':'backup'}]
        self.tv.active_source_id='primary';self.tv.tried_sources={'primary'}
        self.tv.recovery_attempts=[0,60,120,180,240,300]
        self.recover(480)
        self.assertEqual(self.tv.active_source_id,'backup:other')
        self.tv.start_stream.assert_called_once()

    def test_actual_start_uses_selected_backup_url(self):
        self.tv.channels[0]['sources']=[{'id':'primary','url':'one'}, {'id':'backup','url':'two'}]
        self.tv.active_source_id='backup';self.tv.tried_sources={'primary'}
        self.tv.volume=100;self.tv.muted=False;self.tv.root=Mock();self.tv.video=Mock()
        self.tv.player=None
        player=Mock()
        from concurrent.futures import Future
        self.tv.player_future=Future();self.tv.player_future.set_result(player)
        with patch('mijntv.tv.Player',return_value=player):
            TV.start_stream(self.tv,self.tv.channels[0])
        player.play.assert_called_once_with('two')
        self.assertEqual(self.tv.tried_sources,{'primary','backup'})
        self.assertEqual(self.tv.selected,0)

    def test_zap_burst_only_loads_final_selection(self):
        self.tv.channels=[{'id':str(i),'available':True,'label':str(i)} for i in range(20)]
        self.tv.menu_open=False;self.tv.active_source_id=None;self.tv.pending_zap=None
        self.tv.root=Mock();callbacks={}
        def after(delay,callback):
            handle=len(callbacks)+1;callbacks[handle]=callback;return handle
        self.tv.root.after.side_effect=after
        self.tv.root.after_cancel.side_effect=lambda handle: callbacks.pop(handle)
        for name in ('error','home','banner','banner_label'):
            setattr(self.tv,name,Mock())
        self.tv.update_programme=Mock();self.tv.show_banner=Mock();self.tv.loading=True
        for index in range(1,20):
            self.tv.choose(index)
        self.tv.start_stream.assert_not_called()
        self.assertFalse(self.tv.loading)
        self.assertEqual(len(callbacks),1)
        next(iter(callbacks.values()))()
        self.tv.start_stream.assert_called_once_with(self.tv.channels[19])

    def test_startup_wait_does_not_block_latest_channel_selection(self):
        from concurrent.futures import Future
        self.tv.start_stream=TV.start_stream.__get__(self.tv,TV)
        self.tv.player=None;self.tv.player_future=Future();self.tv.root=Mock();self.tv.video=Mock()
        self.tv.start_stream({'url':'first'})
        self.tv.root.after.assert_called_once()
        self.tv.player_future.set_result(Mock())
        self.tv.volume=100;self.tv.muted=False;self.tv.tried_sources=set()
        self.tv.start_stream({'id':'latest','url':'last'})
        self.tv.player.play.assert_called_once_with('last')

    def test_saved_software_decoder_is_used_by_new_player(self):
        self.tv.player=None;self.tv.display_settings={'decoder':'software'}
        self.tv.volume=100;self.tv.muted=False;self.tv.root=Mock();self.tv.video=Mock()
        self.tv.tried_sources=set()
        def thread(target,daemon):
            worker=Mock();worker.start.side_effect=target;return worker
        with patch('mijntv.tv.threading.Thread',side_effect=thread), patch('mijntv.tv.Player') as player:
            TV.start_stream(self.tv,{'id':'channel','url':'stream'})
        player.assert_called_once_with(self.tv.video.winfo_id(),hwdec='no')
        player.return_value.play.assert_called_once_with('stream')

    def test_fps_overlay_reports_video_screen_and_drops_and_can_be_hidden(self):
        self.tv.root=Mock();self.tv.fps_label=Mock();self.tv.display_settings={'show_fps':True}
        self.tv.player.snapshot.return_value={'estimated-vf-fps':25.0,'display-fps':60.0,'frame-drop-count':3}
        self.tv.update_fps()
        self.tv.fps_label.configure.assert_called_once_with(text='Video 25.0 fps · TV 60 Hz · drops 3')
        self.tv.fps_label.lift.assert_called_once()
        self.tv.display_settings['show_fps']=False;self.tv.update_fps()
        self.tv.fps_label.place_forget.assert_called_once()

    def test_only_advancing_visible_source_is_remembered(self):
        self.tv.store=Mock(); self.tv.active_source_id='backup'
        self.tv.channels=[{'id':'favorite','sources':[{'id':'primary'},{'id':'backup'}]}]
        base={'pause':False,'core-idle':False,'seeking':False,'paused-for-cache':False,
              'aid':1,'current-ao':'alsa','audio-out-params/samplerate':48000}
        def sample(t, black=False, checked=None):
            with patch('mijntv.tv.time.monotonic',return_value=t):
                self.tv.remember_healthy_source(dict(base, **{'time-pos':t,'video-black':black,
                    'video-checked-at':t if checked is None else checked}))
        sample(0);sample(15)
        self.tv.store.remember_source.assert_not_called()
        sample(30)
        self.tv.store.remember_source.assert_called_once_with('favorite','backup')
        self.assertEqual(self.tv.channels[0]['sources'][0]['id'],'backup')
        self.tv.remembered_source=None
        sample(45,True);sample(60,True);sample(90,True)
        sample(100,checked=0);sample(120,black=None)
        self.assertEqual(self.tv.store.remember_source.call_count,1)
        sample(130);sample(145)
        self.assertEqual(self.tv.store.remember_source.call_count,1)
        sample(160)
        self.assertEqual(self.tv.store.remember_source.call_count,2)

    def test_black_picture_switches_source_and_forgets_preference(self):
        self.tv.store=Mock(); self.tv.channels[0]['id']='favorite'
        self.tv.channels[0]['sources']=[{'id':'black','url':'one'},{'id':'healthy','url':'two'}]
        self.tv.active_source_id='black';self.tv.tried_sources={'black'}
        with patch('mijntv.tv.time.monotonic',return_value=100):
            self.tv.recover_stream('black_picture',{'video-black':True})
        self.assertEqual(self.tv.active_source_id,'healthy')
        self.tv.store.forget_source.assert_called_once_with('favorite','black')
        self.tv.start_stream.assert_called_once_with(self.tv.channels[0])

    def test_black_preference_is_removed_even_during_retry_cooldown(self):
        self.tv.store=Mock();self.tv.channels[0]['id']='favorite';self.tv.active_source_id='black'
        self.tv.recovery_attempts=[100]
        with patch('mijntv.tv.time.monotonic',return_value=110):
            self.tv.recover_stream('black_picture',{})
        self.tv.store.forget_source.assert_called_once_with('favorite','black')
        self.tv.start_stream.assert_not_called()

    def test_home_and_recordings_are_never_restarted(self):
        self.tv.watching=False;self.recover(100)
        self.tv.watching=True;self.tv.playing_recording='recording';self.recover(200)
        self.tv.start_stream.assert_not_called()

    def test_failed_player_creation_retries_same_favorite_without_source_penalty(self):
        from concurrent.futures import Future
        tv=self.tv
        tv.start_stream=TV.start_stream.__get__(tv,TV)
        tv.root=Mock();tv.video=Mock();tv.player=None
        tv.volume=100;tv.muted=False;tv.tried_sources=set()
        tv.active_source_id='primary'
        tv.channels=[{'id':'favorite','sources':[{'id':'primary','url':'one','account':'primary'},
                                               {'id':'backup','url':'two','account':'backup'}]}]
        tv.player_future=Future();tv.player_future.set_exception(RuntimeError('mpv startup'))
        tv.recover_stream=Mock()
        with patch('mijntv.tv.time.monotonic',return_value=100), self.assertLogs('mijntv.stream',level='INFO') as logs:
            tv.start_stream(tv.channels[0])
        self.assertFalse(tv.loading)
        self.assertEqual(tv.active_source_id,'primary')
        self.assertEqual(tv.recovery_attempts,[])
        tv.recover_stream.assert_not_called();tv.store.forget_source.assert_not_called()
        self.assertIn('player_start_failed stage=player_init attempt=1', '\n'.join(logs.output))
        delay,retry=tv.root.after.call_args.args
        self.assertEqual(delay,1000)
        player=Mock();tv.player_future=Future();tv.player_future.set_result(player)
        with patch('mijntv.tv.time.monotonic',return_value=120):retry()
        player.play.assert_called_once_with('one')
        self.assertTrue(tv.loading);self.assertEqual(tv.loading_started,120)
        self.assertEqual(tv.player_start_failures,0)

    def test_local_ipc_failure_keeps_source_and_retries_with_clean_player(self):
        tv=self.tv;tv.start_stream=TV.start_stream.__get__(tv,TV)
        player=tv.player;player.process.poll.return_value=None
        player.play.side_effect=OSError('local ipc')
        tv.root=Mock();tv.volume=100;tv.muted=False
        tv.active_source_id='backup';tv.tried_sources={'backup'}
        tv.channels=[{'id':'favorite','sources':[{'id':'primary','url':'one'}, {'id':'backup','url':'two'}]}]
        tv.start_stream(tv.channels[0])
        player.close.assert_called_once()
        self.assertIsNone(tv.player)
        self.assertFalse(tv.loading)
        self.assertEqual(tv.active_source_id,'backup')
        tv.store.forget_source.assert_not_called()
        self.assertEqual(tv.root.after.call_args.args[0],1000)

    def test_local_player_retry_is_bounded_without_stream_failure(self):
        from concurrent.futures import Future
        tv=self.tv;tv.start_stream=TV.start_stream.__get__(tv,TV)
        tv.root=Mock();tv.video=Mock();tv.player=None
        tv.volume=100;tv.muted=False;tv.tried_sources=set()
        for attempt in range(3):
            tv.player_future=Future();tv.player_future.set_exception(RuntimeError('mpv startup'))
            tv.start_stream(tv.channels[0])
        self.assertEqual(tv.root.after.call_count,2)
        self.assertIsNone(tv.pending_zap)
        self.assertFalse(tv.loading)
        self.assertEqual(tv.recovery_attempts,[])
        self.assertIn('videospeler',tv.show_error.call_args.args[0])

    def test_pending_player_initialization_does_not_inherit_old_loading_timeout(self):
        from concurrent.futures import Future
        tv=self.tv;tv.start_stream=TV.start_stream.__get__(tv,TV)
        tv.root=Mock();tv.video=Mock();tv.player=None;tv.player_future=Future()
        tv.loading=True;tv.loading_started=0
        with patch('mijntv.tv.time.monotonic',return_value=100):tv.start_stream(tv.channels[0])
        self.assertFalse(tv.loading)
        self.assertIsNotNone(tv.pending_zap)

    def test_real_stream_timeout_still_recovers_after_actual_load(self):
        tv=self.tv;tv.root=Mock();tv.player=None;tv.pending_zap=None
        tv.update_watch_clock=Mock();tv.message_until=1000
        tv.loading=True;tv.loading_started=100
        tv.recover_stream=Mock()
        with patch('mijntv.tv.time.monotonic',return_value=149):tv._poll_player()
        tv.recover_stream.assert_not_called()
        with patch('mijntv.tv.time.monotonic',return_value=151):tv._poll_player()
        tv.recover_stream.assert_called_once_with('loading_timeout',None)

    def test_initial_av_clock_stall_reopens_primary_before_account_fallback(self):
        tv=self.tv;tv.active_source_id='primary';tv.tried_sources={'primary'}
        tv.channels=[{'id':'favorite','sources':[{'id':'primary','url':'one','account':'primary'},{'id':'backup','url':'two','account':'backup'}]}]
        snapshot={'time-pos':26.32,'audio-pts':44.64,'video-black':False,'video-checked-at':98,
                  'pause':False,'core-idle':False,'paused-for-cache':False,'seeking':False,
                  'current-ao':'alsa','audio-out-params/samplerate':44100,
                  'demuxer-cache-state':{'eof':False,'underrun':False,'cache-duration':24.5,'raw-input-rate':97620}}
        player=tv.player
        with patch('mijntv.tv.time.monotonic',return_value=100):tv.recover_stream('stalled',snapshot)
        self.assertEqual(tv.active_source_id,'primary')
        self.assertEqual(tv.recovery_attempts,[])
        tv.store.forget_source.assert_not_called();player.close.assert_called_once()
        tv.start_stream.assert_called_once_with(tv.channels[0])
        # A repeat on the same source must still be able to fail over.
        snapshot['video-checked-at']=158
        with patch('mijntv.tv.time.monotonic',return_value=160):tv.recover_stream('stalled',snapshot)
        self.assertEqual(tv.active_source_id,'backup')
        self.assertEqual(tv.recovery_attempts,[160])
