"""A remote whose arrows are keyboard events and OK is mouse button one."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
try:
    import tkinter as tk
except ImportError:
    tk=None
from mijntv.tv import TV


@unittest.skipUnless(tk and os.environ.get('DISPLAY'),'Tk en een X-display nodig')
class RemoteMouseOKTests(unittest.TestCase):
    def test_mouse_ok_opens_quality_submenu_and_confirms_arrow_selection(self):
        root=tk.Tk();root.geometry('1280x720')
        try:
            tv=TV.__new__(TV);tv.root=root;tv.scale=1;tv.playing_cast=True;tv.cast_quality='auto'
            tv.cast_url='https://www.youtube.com/watch?v=abcdefghijk';tv.loading=False
            tv.player=Mock();tv.player.snapshot.return_value={'time-pos':12,'video-params':{'w':640,'h':360}}
            tv.player.generation=1;tv.cast_subtitles=False
            tv.player.subtitle_tracks.return_value=[{'id':4,'type':'sub','lang':'nl'}]
            tv.store=Mock();tv.start_stream=Mock();tv.menu_open=False;tv.discover=None
            tv.programme_pointer_navigation=True;tv.programme_pointer_target=None
            tv.programme_dialog=tk.Frame(root);tv.programme_dialog_title=tk.Label(tv.programme_dialog)
            tv.programme_dialog_title.pack();tv.programme_dialog_rows=tk.Frame(tv.programme_dialog);tv.programme_dialog_rows.pack()
            root.bind('<Motion>',tv.programme_pointer_motion,add='+');root.update()
            tv.cast_playback_menu();root.update()
            def mouse_ok():
                button=tv.programme_dialog_rows.winfo_children()[tv.programme_action_selected]
                self.assertEqual(root.winfo_pointerxy(),tv.programme_pointer_target)
                x,y=button.winfo_width()//2,button.winfo_height()//2
                button.event_generate('<ButtonPress-1>',x=x,y=y);root.update()
                button.event_generate('<ButtonRelease-1>',x=x,y=y);root.update()
            mouse_ok()
            self.assertEqual(len(tv.programme_actions),6)
            tv.key(SimpleNamespace(keysym='Down'));root.update()
            self.assertEqual(tv.programme_action_selected,1)
            mouse_ok()
            self.assertEqual(tv.cast_quality,'1080')
            tv.start_stream.assert_called_once_with({'url':tv.cast_url})
            tv.cast_playback_menu();root.update()
            tv.key(SimpleNamespace(keysym='Down'));root.update();mouse_ok()
            self.assertEqual(len(tv.programme_actions),3)
            tv.key(SimpleNamespace(keysym='Down'));root.update();mouse_ok()
            self.assertTrue(tv.cast_subtitles)
            tv.player.command.assert_any_call('set_property','sid',4)
            tv.player.command.assert_any_call('set_property','sub-visibility',True)
            tv.store.set_setting.assert_any_call('youtube_subtitles','on',timeout=0)
            tv.start_stream.assert_called_once_with({'url':tv.cast_url})
        finally:root.destroy()
