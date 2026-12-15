import io
import queue
import unittest
from unittest.mock import Mock
from mijntv.player import Player
from mijntv.mobile import MobilePlayback
from mijntv.spoken import safe_audio, spoken_audio


class SpokenAudioTests(unittest.TestCase):
    def test_selects_normal_audio_instead_of_selected_spoken_track(self):
        tracks=[{'type':'audio','id':1,'lang':'gos','selected':True},
                {'type':'audio','id':2,'lang':'dut'}]
        self.assertEqual(safe_audio(tracks),(2,False))
        self.assertEqual(safe_audio([tracks[0]]),(None,True))
        self.assertEqual(safe_audio([{'type':'video','id':1}]),(None,False))
        self.assertTrue(spoken_audio({'lang':'dut','title':'Gesproken ondertiteling'}))
        self.assertFalse(spoken_audio({'lang':'dut','title':'Nederlands'}))

    def test_player_keeps_spoken_only_audio_disabled_and_reports_once(self):
        player=Player.__new__(Player);player.audio_rejected=False;player.audio_choice=None
        player.generation=3;player.events=queue.Queue();player.command=Mock()
        tracks=[{'type':'audio','id':1,'lang':'gos'}]
        player.check_audio(tracks);player.check_audio(tracks)
        player.command.assert_called_once_with('set_property','aid','no')
        self.assertEqual(player.events.get_nowait(),{'event':'spoken-subtitles','generation':3})
        self.assertTrue(player.events.empty())

    def test_player_enables_only_the_normal_track(self):
        player=Player.__new__(Player);player.audio_rejected=False;player.audio_choice=None
        player.events=queue.Queue();player.command=Mock()
        player.check_audio([{'type':'audio','id':1,'lang':'gos'}, {'type':'audio','id':2,'lang':'dut'}])
        player.command.assert_called_once_with('set_property','aid',2)
        self.assertTrue(player.events.empty())

    def diagnose(self,languages):
        text=''.join('  Stream #0:'+str(i+1)+'[0x101]('+lang+'): Audio: aac\n' for i,lang in enumerate(languages))+'Stream mapping:\n'
        process=Mock();process.stderr=io.BytesIO(text.encode())
        session={'process':process,'kind':'live','failure':'unknown','block_spoken':Mock()}
        MobilePlayback._diagnose(session)
        return session

    def test_mobile_blocks_spoken_only_source_but_keeps_mixed_source(self):
        session=self.diagnose(['gos'])
        self.assertEqual(session['failure'],'spoken_subtitles')
        session['block_spoken'].assert_called_once();session['process'].kill.assert_called_once()
        session=self.diagnose(['gos','dut'])
        self.assertEqual(session['failure'],'unknown')
        session['block_spoken'].assert_not_called();session['process'].kill.assert_not_called()
