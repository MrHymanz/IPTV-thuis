import tempfile
import unittest
from mijntv.store import Store
from mijntv.tv_state import TVState


class TVStateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(directory.name)
        self.state = TVState(self.store)
        self.channels = [{'id':'one', 'available':True}, {'id':'two', 'available':True}]

    def test_same_live_favorite_survives_reordering_and_restart(self):
        self.state.remember('live', 'two')
        restarted = TVState(self.store)
        self.assertEqual(restarted.load(self.channels)['index'], 1)
        self.assertEqual(restarted.load(list(reversed(self.channels)))['index'], 0)
        self.assertEqual(restarted.load(self.channels)['screen'], 'live')

    def test_removed_or_unavailable_favorite_does_not_play_another_channel(self):
        self.state.remember('live', 'two')
        self.assertEqual(self.state.load(self.channels[:1])['screen'], 'home')
        self.channels[1]['available'] = False
        self.assertEqual(self.state.load(self.channels)['screen'], 'home')

    def test_discovery_tab_is_restored_without_starting_a_video(self):
        self.state.remember('discover', 'two', 'series')
        self.assertEqual(self.state.load(self.channels), {'screen':'discover', 'index':1, 'kind':'series'})
        self.state.remember('home')
        self.assertEqual(self.state.load(self.channels)['screen'], 'home')
        self.assertEqual(self.store.setting('tv_last_channel'), 'two')

    def test_default_and_invalid_state_leave_tv_on_home(self):
        self.assertEqual(self.state.load([])['screen'], 'home')
        self.store.set_setting('tv_screen', 'provider-url')
        self.store.set_setting('tv_discover_kind', 'unknown')
        self.assertEqual(self.state.load([]), {'screen':'home', 'index':None, 'kind':'movie'})

    def test_locked_catalogue_does_not_block_restoring_unchanged_live_state(self):
        import sqlite3,time
        self.state.remember('live', 'two')
        with sqlite3.connect(self.store.path) as writer:
            writer.execute('BEGIN IMMEDIATE')
            start=time.monotonic()
            self.assertTrue(self.state.remember('live', 'two'))
            self.assertLess(time.monotonic()-start, .5)

    def test_locked_catalogue_defers_and_keeps_latest_navigation(self):
        import sqlite3,time
        self.state.remember('home', 'one')
        with sqlite3.connect(self.store.path) as writer:
            writer.execute('BEGIN IMMEDIATE')
            start=time.monotonic()
            self.assertFalse(self.state.remember('live', 'two'))
            self.assertFalse(self.state.remember('discover', kind='series'))
            self.assertLess(time.monotonic()-start, .5)
            self.assertEqual(self.store.setting('tv_screen'), 'home')
        self.assertTrue(self.state.flush())
        self.assertEqual(self.state.load(self.channels), {'screen':'discover','index':1,'kind':'series'})
