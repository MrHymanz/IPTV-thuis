"""Remote navigation and rendering of the actual native discovery view."""
import io
import gc
import os
import queue
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from test_tv_vod import VODFixture
try:
    import tkinter as tk
    from mijntv.tv import TV
except (ImportError, AttributeError):
    TV = None


@unittest.skipUnless(TV and os.environ.get('DISPLAY'), 'Tk en X11 nodig')
class DiscoverNativeTests(VODFixture, unittest.TestCase):
    def setUp(self):
        gc.collect()
        super().setUp()
        from PIL import Image
        data = io.BytesIO()
        Image.new('RGB', (40, 60), '#274056').save(data, 'PNG')
        self.services.artwork = Mock()
        self.services.artwork.get.return_value = (data.getvalue(), 'image/png')
        self.tv = TV(self.store, 8080, fullscreen=True, recordings=self.recordings, services=self.services)
        self.addCleanup(self.cleanup_tv)
        self.errors = []
        self.tv.root.report_callback_exception = lambda *error: self.errors.append(error)
        self.view = self.tv.discover
        self.tv.menu_choose(3)
        self.wait(lambda: not self.view.busy)

    def cleanup_tv(self):
        self.tv.close_workers()
        if 'report_callback_exception' in self.tv.root.__dict__:
            del self.tv.root.report_callback_exception
        self.tv.casting.close()
        if self.tv.player:
            self.tv.player.close()
        self.tv.logo_requests.put(None)
        for timer in self.tv.root.tk.call('after', 'info'):
            self.tv.root.after_cancel(timer)
        self.tv.root.destroy()
        self.view = self.tv = None
        errors = [str(error[1]) for error in self.errors]
        self.errors.clear()
        gc.collect()
        self.assertFalse(errors)

    def pump(self, seconds=.1):
        end = time.monotonic()+seconds
        while time.monotonic() < end:
            self.tv.root.update()
            time.sleep(.005)

    def wait(self, condition):
        end = time.monotonic()+4
        while not condition() and time.monotonic() < end:
            self.pump(.02)
        self.assertTrue(condition())
        self.pump(.05)

    def key(self, name, char=''):
        self.tv.key(SimpleNamespace(keysym=name, char=char))
        self.pump(.02)

    def test_side_menu_hotkeys_and_navigation_return(self):
        self.assertTrue(self.view.visible)
        self.assertEqual(len(self.tv.menu_buttons), 4)
        self.key('F2')
        self.assertTrue(self.tv.menu_open)
        self.assertEqual(self.tv.menu_selected, 3)
        self.key('Up')
        self.assertEqual(self.tv.menu_selected, 2)
        self.key('o')
        self.assertFalse(self.tv.menu_open)
        self.assertEqual(self.view.focus, 'tab-movie')
        self.key('Escape')
        self.assertFalse(self.view.visible)
        self.assertTrue(self.tv.home.winfo_ismapped())

    def test_physical_search_enter_and_remote_onscreen_keyboard(self):
        self.view.search()
        self.key('f', 'F'); self.key('i', 'i')
        self.key('Return')
        self.wait(lambda: not self.view.busy)
        self.assertEqual(self.view.query, 'Fi')
        self.assertIsNone(self.view.modal)
        self.view.search()
        self.key('Right'); self.key('Return')
        self.assertEqual(self.view.modal['search'], 'FiB')
        self.key('Escape')
        self.assertEqual(self.view.focus, 'search')

    def test_every_title_is_reachable_across_native_pages(self):
        seen = set()
        for page in range(4):
            seen.update(i['id'] for i in self.view.page['items'][:7])
            self.view.paginate(1)
            self.wait(lambda: not self.view.busy)
        self.assertEqual(seen, {str(i) for i in range(1, 24)})
        self.assertEqual(self.view.offset, 21)
        self.view.paginate(-1)
        self.wait(lambda: not self.view.busy)
        self.assertEqual(self.view.offset, 14)

    def test_catalogue_scrolls_rows_in_both_directions_before_leaving_for_history(self):
        self.series[:] = [dict(self.series[0],series_id=30+i,name=f'Serie {i:02}') for i in range(28)]
        with self.store.connect() as db:
            db.execute("DELETE FROM vod_meta WHERE kind='series'")
        for kind in ('movie','series'):
            with self.subTest(kind=kind):
                self.view.switch(kind);self.wait(lambda:not self.view.busy)
                self.view.focus='item-0'
                self.key('Down');self.wait(lambda:not self.view.busy)
                self.assertTrue(self.view.grid_mode)
                self.assertEqual(self.view.focus,'item-7')
                self.assertEqual(len([b for b in self.view.buttons if b['key'].startswith('item-')]),21)
                self.key('Down');self.key('Down');self.wait(lambda:not self.view.busy)
                self.assertEqual(self.view.offset,7)
                self.assertEqual(self.view.focus,'item-14')
                self.key('Up');self.key('Up');self.key('Up');self.wait(lambda:not self.view.busy)
                self.assertEqual(self.view.offset,0)
                self.assertEqual(self.view.focus,'item-0')
                self.assertTrue(self.view.grid_mode)
                self.key('Up');self.wait(lambda:not self.view.busy)
                self.assertFalse(self.view.grid_mode)
                self.assertEqual(self.view.focus,'hero')

    def test_grid_keeps_column_and_left_edge_opens_shared_menu(self):
        self.view.focus='item-3'
        self.key('Down');self.wait(lambda:not self.view.busy)
        self.assertEqual(self.view.focus,'item-10')
        self.key('Down');self.key('Up')
        self.assertEqual(self.view.focus,'item-10')
        self.view.focus='item-7'
        self.key('Left')
        self.assertTrue(self.tv.menu_open)
        self.key('F2')
        self.key('Right')
        self.assertEqual(self.view.focus,'item-8')
        self.key('Left')
        self.assertEqual(self.view.focus,'item-7')
        self.view.focus='item-20'
        self.key('Down');self.wait(lambda:not self.view.busy)
        self.assertEqual(self.view.offset,7)
        self.assertEqual(self.view.focus,'item-15')
        self.key('Down')
        self.assertEqual(self.view.focus,'item-15')

    def test_series_seasons_episode_paging_and_shared_preferences(self):
        self.view.switch('series')
        self.wait(lambda: not self.view.busy)
        self.view.open_detail(self.view.page['items'][0])
        self.wait(lambda: not self.view.busy)
        self.assertEqual(self.view.focus, 'episode-0')
        self.view.paginate(1)
        self.assertEqual(self.view.episode_offset, 5)
        self.view.set_season(2)
        self.assertEqual([e['id'] for e in self.view.episodes()], ['200'])
        self.view.toggle_autoplay()
        self.wait(lambda: not self.library.profile()['preferences']['autoplay_next'])
        self.view.toggle_subtitles()
        self.wait(lambda: self.library.profile()['preferences']['subtitle_language'] == 'off')

    def test_watchlist_and_back_restore_remote_focus(self):
        self.view.focus = 'item-0'
        self.view.open_detail(self.view.page['items'][0])
        self.wait(lambda: not self.view.busy)
        self.view.save()
        self.wait(lambda: len(self.view.library['saved']) == 1)
        self.key('Escape')
        self.assertIsNone(self.view.detail)
        self.assertEqual(self.view.focus, 'item-0')
        self.view.show_saved()
        self.assertEqual(self.view.scope, 'saved')
        self.assertTrue(any(b['key'] == 'item-0' for b in self.view.buttons))

    def test_global_search_opens_a_cached_title_and_series_audit_is_remote_accessible(self):
        self.view.search(True);self.view.modal['search']='Film 01';self.view.search_action('Zoeken')
        self.wait(lambda: self.view.modal is not None and 'options' in self.view.modal and not self.view.busy)
        self.assertIn('Film',self.view.modal['options'][0][0])
        self.key('Return');self.wait(lambda: self.view.detail is not None and not self.view.busy)
        self.assertEqual(self.view.detail['id'],'1')
        self.key('Escape');self.wait(lambda: not self.view.busy)
        self.view.switch('series');self.wait(lambda: not self.view.busy)
        self.view.open_detail(self.view.page['items'][0]);self.wait(lambda: not self.view.busy)
        manager=Mock();self.services.catalog_management=manager
        manager.series_status.return_value={'updated':1700000000,'comparison':'Alleen uitgezonden afleveringen','seasons':[{'season':1,'available':13,'missing':None}]}
        self.view.series_availability(True)
        self.wait(lambda: self.view.modal is not None and self.view.modal['title']=='Afleveringen en aanbod' and not self.view.busy)
        manager.series_status.assert_called_once_with('30',refresh=True,compare=False)
        self.assertTrue(any('Seizoen 1: 13' in label for label,_ in self.view.modal['options']))

    def test_failed_movie_starts_next_source_without_changing_title_identity(self):
        self.movies.append(dict(self.movies[0],stream_id=99,name='NL - Film 01 4K (2001)'))
        with self.store.connect() as db:
            db.execute("DELETE FROM vod_meta WHERE kind='movie'")
        self.vod.catalog('movie')
        self.view.open_detail(dict(kind='movie',id='1'))
        self.wait(lambda: not self.view.busy)
        self.tv.start_stream=Mock()
        self.tv.player=Mock()
        self.tv.player.events=queue.Queue()
        self.tv.player.snapshot.return_value={'time-pos':0,'duration':6000,'track-list':[]}
        self.view.start(dict(kind='movie',id='1',signature=self.signature))
        self.wait(lambda: self.view.playing is not None)
        self.assertEqual(self.view.native.session['source_id'],'1')
        self.view.player_event({'event':'end-file','reason':'error'})
        self.wait(lambda: self.view.playing is not None and self.view.native.session['source_id']=='99')
        self.assertEqual(self.view.playing['id'],'1')
        self.assertEqual(self.tv.start_stream.call_count,2)
        self.assertEqual(len(self.streams.external_accounts),1)

    def test_actual_playback_controls_and_next_countdown_cancel(self):
        self.view.switch('series')
        self.wait(lambda: not self.view.busy)
        self.view.open_detail(self.view.page['items'][0])
        self.wait(lambda: not self.view.busy)
        episode = dict(self.view.episodes()[0], signature=self.signature)
        self.tv.start_stream = Mock()
        self.tv.player = Mock()
        self.tv.player.events = queue.Queue()
        self.tv.player.snapshot.return_value = {'time-pos':30, 'duration':2400, 'track-list':[dict(id=1, type='audio', lang='gos'), dict(id=2, type='audio', lang='eng', title='Original'), dict(id=3, type='sub', lang='nld')]}
        self.view.start(episode)
        self.wait(lambda: self.view.playing is not None)
        self.assertFalse(self.view.visible)
        self.assertTrue(self.tv.banner.winfo_ismapped())
        self.tv._poll_player()
        self.assertTrue(self.tv.banner.winfo_ismapped())
        self.tv.message_until=time.monotonic()-1
        self.tv._poll_player()
        self.pump(.02)
        self.assertFalse(self.tv.banner.winfo_ismapped())
        self.view.player_event({'event':'file-loaded'})
        self.tv.player.command.assert_any_call('set_property', 'aid', 2)
        self.tv.player.command.assert_any_call('set_property', 'sid', 3)
        self.key('Return')
        self.tv.player.command.assert_any_call('cycle', 'pause')
        self.key('Right')
        self.tv.player.command.assert_any_call('seek', 15, 'relative')
        self.key('Down')
        self.assertFalse(self.tv.banner.winfo_ismapped())
        panel=self.view.canvas.coords(self.view.canvas.find_all()[0])
        self.assertAlmostEqual(panel[0],0,delta=1)
        self.assertAlmostEqual(panel[1],0,delta=1)
        self.assertAlmostEqual(panel[2],self.view.canvas.winfo_width(),delta=1)
        self.assertAlmostEqual(panel[3],self.view.canvas.winfo_height(),delta=1)
        self.key('Down'); self.key('Return')
        self.assertEqual(self.view.modal['title'], 'Audiotaal')
        self.assertEqual(len(self.view.modal['options']), 1)
        self.key('Escape')
        self.assertFalse(self.view.canvas.winfo_ismapped())
        self.view.player_event({'event':'end-file', 'reason':'eof'})
        self.assertTrue(self.view.visible)
        self.assertIsNotNone(self.view.autoplay_at)
        self.key('Escape')
        self.assertIsNone(self.view.autoplay_at)
        self.wait(lambda: not self.streams.external_accounts)
        self.assertEqual(self.library.snapshot()['history'][0]['episode']['id'], '102')

    def test_controls_fit_at_full_hd_and_720p(self):
        for width, height in ((1920,1080), (1280,720)):
            self.tv.root.attributes('-fullscreen', False)
            self.tv.root.geometry(f'{width}x{height}')
            self.pump(.1)
            self.view.draw()
            for b in self.view.buttons:
                x,y,w,h = b['box']
                self.assertGreaterEqual(x, 286)
                self.assertLessEqual(x+w, 1920)
                self.assertLessEqual(y+h, 1024)
                self.assertLessEqual((x+w-286)*self.view.sx, self.view.canvas.winfo_width()+1)
            self.assertTrue(self.view.canvas.winfo_ismapped())

    def test_centered_filter_dialog_accepts_pointer_selection(self):
        self.view.focus='filters'
        self.key('Return')
        button=self.view.buttons[0]
        x,y,w,h=button['box']
        self.view.click(SimpleNamespace(x=(x+w/2-286)*self.view.sx,y=(y+h/2)*self.view.sy))
        self.pump(.05)
        self.assertNotEqual(self.view.modal['title'],'Filters')

    def test_filter_picker_and_cancel_restore_focus(self):
        self.view.focus = 'filters'
        self.key('Return')
        self.assertEqual(self.view.modal['title'], 'Filters')
        self.key('Down'); self.key('Down'); self.key('Return')
        self.assertEqual(self.view.modal['title'], 'Beoordeling')
        self.key('Down'); self.key('Return')
        self.wait(lambda: not self.view.busy)
        self.assertEqual(self.view.options['min_rating'], '6')
        self.assertEqual(self.view.focus, 'filters')
        self.view.filters('category')
        self.key('Escape')
        self.assertEqual(self.view.focus, 'filters')

    def test_restart_reopens_discovery_on_same_tab(self):
        self.view.switch('series')
        self.wait(lambda: not self.view.busy)
        self.assertEqual(self.store.setting('tv_screen'), 'discover')
        self.cleanup_tv()
        self.tv = TV(self.store, 8080, fullscreen=True, recordings=self.recordings, services=self.services)
        self.view = self.tv.discover
        self.tv.root.report_callback_exception = lambda *error: self.errors.append(error)
        self.wait(lambda: self.view.visible and self.view.kind == 'series' and not self.view.busy)
        self.assertFalse(self.tv.watching)
        self.key('Escape')
        self.assertEqual(self.store.setting('tv_screen'), 'home')

    def test_restart_reopens_same_live_favorite_and_manual_input_cancels_restore(self):
        self.store.manual('NPO 1', 'https://example.test/1')
        self.store.manual('NPO 2', 'https://example.test/2')
        self.tv.refresh()
        favorite = self.tv.channels[1]['id']
        self.tv.navigation.remember('live', favorite)
        self.cleanup_tv()
        self.tv = TV(self.store, 8080, fullscreen=True, recordings=self.recordings, services=self.services)
        self.view = self.tv.discover
        self.tv.root.report_callback_exception = lambda *error: self.errors.append(error)
        self.tv.start_stream = Mock()
        self.wait(lambda: self.tv.watching)
        self.assertEqual(self.tv.channels[self.tv.selected]['id'], favorite)
        self.assertFalse(self.view.visible)
        self.tv.restore_pending = True
        self.key('Menu')
        with patch.object(self.tv, 'choose') as choose:
            self.tv.restore_view()
            choose.assert_not_called()

    def test_busy_database_cannot_abort_live_selection(self):
        import sqlite3
        self.store.manual('NPO 1', 'https://example.test/1')
        self.tv.go_home();self.tv.refresh()
        self.tv.start_stream=Mock()
        with sqlite3.connect(self.store.path) as writer:
            writer.execute('BEGIN IMMEDIATE')
            started=time.monotonic()
            self.tv.choose(0)
            self.assertLess(time.monotonic()-started,.5)
            self.assertTrue(self.tv.watching)
            self.pump(.4)
            self.tv.start_stream.assert_called_once()
            self.assertEqual(self.store.setting('tv_screen'),'home')
        self.wait(lambda:self.store.setting('tv_screen')=='live')

    def test_discovery_uses_closed_shared_menu_and_left_edge_opens_it(self):
        self.assertFalse(self.tv.menu_open)
        self.assertFalse(self.tv.menu.winfo_ismapped())
        self.assertFalse(any(b['key'].startswith('nav-') for b in self.view.buttons))
        self.view.focus='tab-movie'
        self.key('Left')
        self.assertTrue(self.tv.menu_open)
        self.assertEqual(self.tv.menu_selected,3)
        self.assertAlmostEqual(self.tv.menu.winfo_width()/self.tv.content.winfo_width(),.32,places=2)
        self.assertTrue(any(self.tv.menu_buttons[3].type(i)=='polygon' for i in self.tv.menu_buttons[3].find_all()))
        self.key('Return')
        self.assertFalse(self.tv.menu_open)
        self.assertTrue(self.view.visible)
        self.assertEqual(self.view.focus,'tab-movie')

    def test_cached_tv_pages_do_not_repeat_backend_query(self):
        self.vod.catalog=Mock(wraps=self.vod.catalog)
        self.view.paginate(1);self.wait(lambda:not self.view.busy)
        self.view.paginate(-1);self.wait(lambda:not self.view.busy)
        self.vod.catalog.assert_not_called()

    def test_removed_backend_category_returns_to_allowed_overview(self):
        import json
        self.store.set_setting('mobile_vod_selection:'+self.vod.configuration()[2],json.dumps({'movie':['1'],'series':['1']}))
        self.vod.start_sync=Mock()
        self.view.category='removed'
        self.view.refresh();self.wait(lambda:not self.view.busy)
        self.assertEqual(self.view.category,'')
        self.assertEqual(len(self.view.page['items']),7)
        self.assertIn('niet meer vrijgegeven',self.view.notice)
