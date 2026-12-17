import subprocess
import unittest
from unittest.mock import patch
from mijntv.audio import audio_device

class AudioTests(unittest.TestCase):
    @patch.dict('os.environ', {'IPTV_AUDIO_DEVICE':'auto'})
    @patch('mijntv.audio.subprocess.run')
    def test_selects_monitor_instead_of_hardcoded_connector(self, run):
        run.return_value.stdout='''card 0: HDMI [HDA Intel HDMI], device 3: HDMI 0 [LG TV]
card 0: HDMI [HDA Intel HDMI], device 7: HDMI 1 [HDMI 1]
card 0: HDMI [HDA Intel HDMI], device 8: HDMI 2 [HDMI 2]
'''
        self.assertEqual(audio_device(),'alsa/hdmi:CARD=HDMI,DEV=0')
        run.return_value.stdout='''card 0: HDMI [HDA Intel HDMI], device 3: HDMI 0 [HDMI 0]
card 0: HDMI [HDA Intel HDMI], device 8: HDMI 2 [Samsung TV]
'''
        self.assertEqual(audio_device(),'alsa/hdmi:CARD=HDMI,DEV=2')

    @patch.dict('os.environ', {'IPTV_AUDIO_DEVICE':'alsa/hdmi:CARD=HDMI,DEV=1'})
    @patch('mijntv.audio.subprocess.run')
    def test_manual_override(self, run):
        self.assertEqual(audio_device(),'alsa/hdmi:CARD=HDMI,DEV=1')
        run.assert_not_called()

    @patch.dict('os.environ', {'IPTV_AUDIO_DEVICE':'auto'})
    @patch('mijntv.audio.subprocess.run')
    def test_unconnected_or_missing_alsa(self, run):
        run.return_value.stdout='card 0: HDMI [HDA Intel HDMI], device 3: HDMI 0 [HDMI 0]\n'
        self.assertEqual(audio_device(),'')
        run.side_effect=FileNotFoundError()
        self.assertEqual(audio_device(),'')


class AudioSettingsTests(unittest.TestCase):
    HARDWARE = '''card 0: PCH [HDA Intel PCH], device 0: ALC269VB Analog [ALC269VB Analog]
card 1: NVidia [HDA NVidia], device 3: HDMI 0 [BENQ E2400HD]
card 1: NVidia [HDA NVidia], device 7: HDMI 1 [HDMI 1]
'''

    def setUp(self):
        import tempfile
        from mijntv.store import Store
        from mijntv.audio import Audio
        self.directory=tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store=Store(self.directory.name)
        self.audio=Audio(self.store)
        patcher=patch('mijntv.audio.subprocess.run')
        self.run=patcher.start()
        self.addCleanup(patcher.stop)
        self.run.return_value.stdout=self.HARDWARE

    def test_lists_aux_and_monitor_using_stable_card_names(self):
        status=self.audio.status()
        self.assertEqual(status['selected'],'auto')
        devices=status['devices']
        self.assertEqual([d['id'] for d in devices],['auto','alsa/plughw:CARD=PCH,DEV=0','alsa/hdmi:CARD=NVidia,DEV=0','alsa/hdmi:CARD=NVidia,DEV=1'])
        self.assertIn('AUX',devices[1]['label'])
        self.assertIn('BENQ E2400HD',devices[2]['label'])
        self.assertTrue(devices[2]['connected'])
        self.assertFalse(devices[3]['connected'])

    def test_selection_persists_and_unknown_devices_cannot_be_saved(self):
        from mijntv.audio import Audio
        device='alsa/plughw:CARD=PCH,DEV=0'
        self.audio.save(device)
        self.assertEqual(Audio(self.store).status()['selected'],device)
        self.assertEqual(self.store.setting('audio_device_resolved'),device)
        for bad in (None,[], 'alsa/plughw:CARD=Missing,DEV=0','../../tmp/file'):
            with self.assertRaises(ValueError):self.audio.save(bad)
        self.assertEqual(self.audio.status()['selected'],device)

    def test_missing_device_is_visible_and_can_return_to_automatic(self):
        self.audio.save('alsa/plughw:CARD=PCH,DEV=0')
        self.run.return_value.stdout=''
        status=self.audio.status()
        self.assertFalse(status['devices'][-1]['available'])
        with patch.dict('os.environ',{'IPTV_AUDIO_DEVICE':'auto'}):self.audio.save('auto')
        self.assertEqual(self.audio.status()['selected'],'auto')
        self.assertEqual(self.store.setting('audio_device_resolved'),'auto')

    def test_automatic_resolution_and_explicit_device_override(self):
        with patch.dict('os.environ',{'IPTV_AUDIO_DEVICE':'auto'}):
            self.audio.save('auto')
        self.assertEqual(self.store.setting('audio_device_resolved'),'alsa/hdmi:CARD=NVidia,DEV=0')
        with patch.dict('os.environ',{'IPTV_AUDIO_DEVICE':'alsa/hdmi:CARD=NVidia,DEV=0'}):
            self.assertEqual(audio_device('alsa/plughw:CARD=PCH,DEV=0'),'alsa/plughw:CARD=PCH,DEV=0')

    def test_player_switches_output_without_loading_or_stopping_video(self):
        from mijntv.player import Player
        from unittest.mock import Mock
        player=Player.__new__(Player)
        player.command=Mock()
        player.set_audio_output('alsa/plughw:CARD=PCH,DEV=0','alsa/plughw:CARD=PCH,DEV=0')
        player.command.assert_called_once_with('set_property','audio-device','alsa/plughw:CARD=PCH,DEV=0')
        self.assertEqual(player.audio_output,'alsa/plughw:CARD=PCH,DEV=0')

    def test_native_output_change_preserves_window_and_current_playback(self):
        try:
            from mijntv.tv import TV
        except ImportError:
            self.skipTest('Tk nodig om de native controller te importeren')
        from types import SimpleNamespace, MethodType
        from unittest.mock import Mock
        from mijntv.display import Display
        player=Mock(audio_output='auto')
        player.set_audio_output.side_effect=lambda choice,resolved:setattr(player,'audio_output',choice)
        tv=SimpleNamespace(store=self.store,player=player,root=Mock(),content=Mock(),
                           display_settings=Display(self.store).settings(),watching=True,restart_requested=False)
        tv.apply_audio_output=MethodType(TV.apply_audio_output,tv)
        tv.check_display=MethodType(TV.check_display,tv)
        self.audio.save('alsa/plughw:CARD=PCH,DEV=0')
        TV.check_display(tv)
        TV.check_display(tv)
        player.set_audio_output.assert_called_once_with('alsa/plughw:CARD=PCH,DEV=0','alsa/plughw:CARD=PCH,DEV=0')
        tv.root.destroy.assert_not_called()
        self.assertTrue(tv.watching)
        self.assertFalse(tv.restart_requested)
