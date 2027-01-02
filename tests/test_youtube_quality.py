import importlib
import importlib.util
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch
from mijntv.youtube_quality import QUALITIES, quality, format_selector
try:
    from mijntv.tv import TV
except ModuleNotFoundError as error:
    if error.name != 'tkinter': raise
    with patch.dict(sys.modules, {'tkinter': ModuleType('tkinter')}):
        TV=importlib.import_module('mijntv.tv').TV


@unittest.skipUnless(importlib.util.find_spec('yt_dlp'), 'yt-dlp installed in the native TV image')
class QualitySelectorTests(unittest.TestCase):
    def select(self, quality_value, formats):
        from yt_dlp import YoutubeDL
        # All URLs are synthetic. Building a selector never fetches media.
        with YoutubeDL({'quiet':True}) as ydl:
            selector=ydl.build_format_selector(format_selector(quality_value))
            return list(selector({'formats':formats,'incomplete_formats':False,'has_merged_format':False}))[0]

    def formats(self):
        return [dict(format_id='audio',vcodec='none',acodec='aac',ext='m4a',url='https://example.test/audio'),
                *[dict(format_id=str(h)+codec,height=h,width=h*16//9,vcodec=codec,acodec='none',
                       ext='mp4',url='https://example.test/video')
                  for h,codec in [(360,'avc1'),(720,'vp9'),(1080,'vp9'),(2160,'vp9')]]]

    def test_1080_beats_lower_h264_and_no_choice_exceeds_its_cap(self):
        formats=self.formats()
        for value in ('auto','1080','720','480','360'):
            with self.subTest(value=value):
                selected=self.select(value, formats)
                height=selected['requested_formats'][0]['height']
                expected={'auto':1080,'1080':1080,'720':720,'480':360,'360':360}[value]
                self.assertEqual(height,expected)

    def test_h264_preferred_only_at_the_same_resolution(self):
        formats=self.formats()
        formats.insert(-1,dict(format_id='1080avc1',height=1080,width=1920,vcodec='avc1',acodec='none',
                              ext='mp4',url='https://example.test/video'))
        self.assertEqual(self.select('1080',formats)['requested_formats'][0]['format_id'],'1080avc1')


class CastQualityMenuTests(unittest.TestCase):
    def setUp(self):
        self.tv=TV.__new__(TV)
        tv=self.tv;tv.playing_cast=True;tv.cast_quality='auto';tv.loading=False
        tv.cast_url='https://www.youtube.com/watch?v=abcdefghijk'
        tv.store=Mock();tv.player=Mock();tv.show_error=Mock();tv.start_stream=Mock()
        tv.show_programme_actions=Mock();tv.go_home=Mock()
        tv.player.snapshot.return_value={'time-pos':123.5,'pause':True,'video-params':{'w':1920,'h':1080}}

    def test_player_snapshot_keeps_only_safe_dimensions_for_the_quality_menu(self):
        import threading
        from mijntv.player import Player
        player=Player.__new__(Player);player.status_lock=threading.Lock()
        player.status={'video-params':{'w':1920,'h':1080,'metadata':'private'}}
        self.assertEqual(player.snapshot()['video-params'],{'w':1920,'h':1080})
        self.assertNotIn('private',str(player.snapshot()))

    def test_change_keeps_position_pause_and_preference_for_next_video(self):
        tv=self.tv
        tv.choose_cast_quality('720')
        self.assertEqual(tv.cast_position,123.5)
        self.assertTrue(tv.cast_restore_pause)
        tv.store.set_setting.assert_called_once_with('youtube_quality','720')
        tv.start_stream.assert_called_once_with({'url':tv.cast_url})
        tv.restore_cast_playback()
        self.assertEqual(tv.player.command.call_args_list,[call('seek',123.5,'absolute'),call('set_property','pause',True)])
        self.assertEqual(tv.cast_position,0)
        self.assertIsNone(tv.cast_restore_pause)

    def test_cast_load_applies_quality_before_opening_the_video(self):
        tv=self.tv;tv.recordings=None;tv.playing_recording='youtube';tv.playing_catchup=None
        tv.selected=0;tv.root=Mock();tv.apply_audio_output=Mock();tv.cast_quality='720'
        tv.player.process.poll.return_value=None
        TV.start_stream(tv,{'url':tv.cast_url})
        calls=tv.player.mock_calls
        quality_call=call.command('set_property','ytdl-format',format_selector('720'))
        self.assertIn(quality_call,calls)
        self.assertLess(calls.index(quality_call),calls.index(call.play(tv.cast_url,proxy='',youtube=True)))

    def test_device_local_proxy_is_passed_only_for_youtube(self):
        tv=self.tv;tv.recordings=None;tv.playing_recording='youtube';tv.playing_catchup=None
        tv.selected=0;tv.root=Mock();tv.apply_audio_output=Mock();tv.store.setting.return_value='http://192.168.1.1:3129'
        tv.player.process.poll.return_value=None
        TV.start_stream(tv,{'url':tv.cast_url})
        tv.player.play.assert_called_once_with(tv.cast_url,proxy='http://192.168.1.1:3129',youtube=True)

    def test_running_playback_does_not_get_paused_after_switch(self):
        tv=self.tv;tv.player.snapshot.return_value={'time-pos':0,'pause':False}
        tv.choose_cast_quality('1080');tv.restore_cast_playback()
        tv.player.command.assert_called_once_with('set_property','pause',False)

    def test_no_reload_for_invalid_same_or_still_loading_choice(self):
        for value,loading in [('invalid',False),('auto',False),('720',True)]:
            self.tv.loading=loading
            self.tv.choose_cast_quality(value)
        self.tv.start_stream.assert_not_called()
        self.tv.store.set_setting.assert_not_called()

    def test_menu_exposes_quality_choices_current_selection_and_resolution(self):
        self.tv.cast_quality='720'
        self.tv.cast_quality_menu()
        title,options=self.tv.show_programme_actions.call_args.args
        self.assertIn('1920×1080',title)
        self.assertEqual([label for label,_ in options[:-1]],
                         [label+(' ✓' if key=='720' else '') for key,label in QUALITIES])
        options[1][1]()
        self.assertEqual(self.tv.cast_quality,'1080')

    def test_first_menu_displays_actual_resolution_instead_of_promising_best_quality(self):
        self.tv.player.snapshot.return_value={'video-params':{'w':640,'h':360}}
        self.tv.cast_playback_menu()
        title,choices=self.tv.show_programme_actions.call_args.args
        self.assertIn('640×360',choices[0][0])
        self.assertNotIn('Beste',choices[0][0])

    def test_arrow_navigation_places_remote_mouse_ok_over_selected_button(self):
        tv=self.tv;tv.programme_pointer_navigation=True;tv.programme_action_selected=1
        tv.root=Mock();tv.programme_dialog=Mock();tv.programme_dialog_rows=Mock();button=Mock()
        tv.programme_dialog_rows.winfo_children.return_value=[Mock(),button]
        button.winfo_ismapped.return_value=True;button.winfo_width.return_value=300;button.winfo_height.return_value=40
        button.winfo_rootx.return_value=100;button.winfo_rooty.return_value=200
        tv.align_programme_pointer()
        self.assertEqual(tv.programme_pointer_target,(250,220))
        button.event_generate.assert_called_once_with('<Motion>',warp=True,x=150,y=20)
        tv.root.winfo_pointerxy.return_value=(250,220);tv.finish_programme_pointer_warp()
        tv.programme_pointer_motion(Mock());self.assertTrue(tv.programme_pointer_navigation)
        tv.root.winfo_pointerxy.return_value=(400,300)
        tv.programme_pointer_motion(Mock());self.assertFalse(tv.programme_pointer_navigation)

    def test_down_opens_cast_controls_without_stopping_or_zapping(self):
        tv=self.tv;tv.restore_pending=False;tv.menu_open=False;tv.cast_pairing_visible=False
        tv.discover=None;tv.programme_actions=None;tv.recording_zap_target=None
        tv.cast_playback_menu=Mock();tv.zap=Mock()
        self.assertEqual(tv.key(SimpleNamespace(keysym='Down')),'break')
        tv.cast_playback_menu.assert_called_once();tv.zap.assert_not_called();tv.go_home.assert_not_called()

    def test_corrupt_saved_quality_falls_back_to_auto(self):
        self.assertEqual(quality('bad'),'auto')
        self.assertEqual(format_selector('bad'),format_selector('auto'))
