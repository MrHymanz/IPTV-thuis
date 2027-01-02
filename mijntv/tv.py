"""Large-button TV interface for an X11 Linux session."""
from concurrent.futures import Future
from collections import deque
import math
import logging
import io
import threading
from pathlib import Path
import queue
import socket
import sqlite3
import time
import tkinter as tk

from .player import Player
from .tv_state import TVState
from .logos import LogoCache
from .recovery import SourceRecovery, retry_interval, buffered_audio_stall
from .live_accounts import preferred as preferred_live, other as fallback_account
from .failback import PrimaryReturn
from .buffering import BufferHealth
from .network_evidence import provider_dns_failed, provider_dns_route
from .network import local_admin_urls
from .display import Display
from .catchup import phase
from .casting import YouTubeReceiver, number
from .youtube_captions import subtitle_tracks, preferred_track, language_label
from .youtube_quality import QUALITIES, quality, format_selector

BG, TILE, WHITE, MUTED, AMBER = '#0c1722', '#1c2c3a', '#f5f7fa', '#b6c7d4', '#ffda83'


class TV:
    def __init__(self, store, port, bootstrap=None, fullscreen=True, recordings=None, services=None):
        self.store, self.port, self.bootstrap = store, port, bootstrap
        self.navigation = TVState(store)
        self.restore_pending = True
        self.recordings = recordings
        self.primary_return = PrimaryReturn(recordings.streams) if recordings and recordings.streams else None
        self.panel_mode = None
        self.panel_selected = 0
        self.menu_open = False
        self.programme_pointer_navigation = False
        self.programme_pointer_target = None
        self.live_preferred_account = preferred_live(store)
        self.live_preference_pending = False
        self.recording_zap_target = None
        self.recording_zap_choice = 0
        self.recording_zap_stopping = False
        self.epg_notice_seen = deque(maxlen=256)
        self.epg_notice_key = None
        self.epg_notice_until = 0
        self.menu_selected = 0
        self.playing_recording = None
        self.playing_catchup = None
        self.playing_cast = False
        self.cast_quality = quality(store.setting('youtube_quality', 'auto'))
        self.cast_subtitles = store.setting('youtube_subtitles', 'off') == 'on'
        self.cast_subtitle_state = None
        self.cast_url = None
        self.cast_restore_pause = None
        self.guide_generation = 0
        self.guide_return = None
        self.recording_filter = 'saved'
        self.programme_actions = None
        self.programme_action_selected = 0
        self.seek_key = None
        self.action_keys = set()
        self.action_releases = {}
        self.seek_release_timer = None
        self.seek_visible_until = 0
        self.seek_started = self.seek_last = 0
        self.seek_step = 15
        self.display_settings = Display(store).settings()
        self.restart_requested = False
        self.volume = max(0, min(100, int(store.setting('volume', '100'))))
        self.muted = False
        self.volume_timer = None
        self.root = tk.Tk()
        self.root.title('IPTV thuis')
        self.root.configure(bg=BG)
        mode = Display(store, native=True).query() if fullscreen else None
        dimensions = mode['current'].split('x') if mode and mode['current'] else None
        self.screen_width = int(dimensions[0]) if dimensions else self.root.winfo_screenwidth()
        self.screen_height = int(dimensions[1]) if dimensions else self.root.winfo_screenheight()
        self.root.tk.call('tk', 'scaling', 96/72)
        if fullscreen:
            self.root.configure(cursor='none')
        self.root.geometry(f'{self.screen_width}x{self.screen_height}' if fullscreen else '1280x720')
        self.root.attributes('-fullscreen', fullscreen)
        self.root.update_idletasks()
        screen_height = self.screen_height if fullscreen else self.root.winfo_height()
        self.scale = max(.65, screen_height * (1-self.display_settings['margin']/50) / 900)
        self.logo_images, self.logo_pending, self.logo_retry = {}, set(), {}
        self.logo_requests, self.logo_results = queue.Queue(), queue.Queue()
        self.logo_cache = LogoCache(Path(store.path).parent)
        self.logo_stop = threading.Event()
        self.logo_thread = threading.Thread(target=self.load_logos,
            args=(self.logo_requests,self.logo_results,self.logo_cache,self.scale,self.logo_stop),daemon=True)
        self.logo_thread.start()
        self.channels, self.selected, self.page = [], 0, 0
        self.watching, self.player, self.pending_zap = False, None, None
        self.message_until = 0
        self.recovery_attempts = []
        self.recovery_pending = None
        self.loading = False
        self.player_start_failures = 0
        self.active_source_id = None
        self.tried_sources = set()
        self.last_diagnostic = 0
        self.last_stream_sample = 0
        self.content = tk.Frame(self.root, bg=BG)
        margin = self.display_settings['margin'] / 100
        self.content.place(relx=margin, rely=margin, relwidth=1-2*margin, relheight=1-2*margin,
                           x=self.display_settings['overscan_x'], y=self.display_settings['overscan_y'],
                           width=-2*self.display_settings['overscan_x'], height=-2*self.display_settings['overscan_y'])
        self.video = tk.Frame(self.content, bg='black')
        self.video.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.video.update_idletasks()
        self.fps_label = tk.Label(self.content, text='', bg='#101820', fg='#d8e1e8',
                                  font=('DejaVu Sans', 10), padx=5, pady=2)

        self.home = tk.Frame(self.content, bg=BG)
        self.home.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.home.lift()
        header = tk.Frame(self.home, bg=BG)
        header.pack(fill='x', padx=60, pady=(35, 20))
        self.icon(header, 'tv', 50).pack(side='left', padx=(0, 15))
        self.label(header, 'IPTV thuis', 25, bold=True).pack(side='left')
        self.clock = self.label(header, '', 23, color=MUTED)
        self.clock.pack(side='right')
        storage = tk.Frame(header, bg=BG)
        storage.pack(side='right', padx=(0, 35))
        self.icon(storage, 'disk', 36).pack(side='left', padx=(0, 10))
        self.storage_label = self.label(storage, '', 17, color=MUTED)
        self.storage_label.pack(side='left')
        self.small_button(header, '☰ Menu', self.toggle_menu).pack(side='right', padx=20)
        self.label(self.home, 'Kies een zender', 42, bold=True).pack(anchor='w', padx=60)
        self.subtitle = self.label(self.home, 'Selecteer een zender en druk op OK.', 17, color=MUTED)
        self.subtitle.configure(height=2, anchor='nw', width=1)
        self.subtitle.pack(anchor='w', fill='x', padx=60, pady=(10, 25))
        self.tiles = tk.Frame(self.home, bg=BG)
        self.tiles.pack(fill='both', expand=True, padx=50)
        self.tiles.grid_propagate(False)
        for col in range(5):
            self.tiles.columnconfigure(col, weight=1, uniform='channels')
        for row in range(2):
            self.tiles.rowconfigure(row, weight=1, uniform='rows')
        self.buttons = []
        self.tile_logos, self.tile_titles = [], []
        for i in range(10):
            b = tk.Button(self.tiles, bg=TILE, fg=WHITE, activebackground='#304a5a', activeforeground=WHITE,
                          font=('DejaVu Sans', int(24*self.scale), 'bold'), wraplength=int(210*self.scale),
                          bd=0, highlightthickness=4, highlightbackground=TILE, highlightcolor=AMBER,
                          takefocus=False, command=lambda i=i: self.choose(self.page*10+i))
            b.grid(row=i//5, column=i%5, sticky='nsew', padx=10, pady=10)
            # Independent regions keep logos aligned when channel names wrap.
            logo = tk.Label(b, bg=TILE, bd=0)
            logo.place(relx=.5, rely=.30, anchor='center')
            title = tk.Label(b, bg=TILE, fg=WHITE, bd=0, anchor='n', justify='center',
                             font=('DejaVu Sans', int(24*self.scale), 'bold'))
            title.place(relx=.05, rely=.53, relwidth=.90, relheight=.42)
            b.bind('<Configure>', lambda event, title=title: title.configure(wraplength=max(1, int(event.width*.9))))
            for child in (logo, title):
                child.bind('<Button-1>', lambda event, b=b: b.invoke())
            self.tile_logos.append(logo)
            self.tile_titles.append(title)
            self.buttons.append(b)
        paging = tk.Frame(self.home, bg=BG)
        paging.pack(pady=20)
        self.previous = self.small_button(paging, '← Vorige', lambda: self.change_page(-1))
        self.previous.pack(side='left', padx=20)
        self.page_label = self.label(paging, '', 20, color=MUTED)
        self.page_label.pack(side='left', padx=20)
        self.next = self.small_button(paging, 'Volgende →', lambda: self.change_page(1))
        self.next.pack(side='left', padx=20)
        self.label(self.home, 'Pijltjes: kiezen    •    OK: kijken    •    Menu: opnames / terugkijken', 17, color=MUTED).pack(pady=(0, 25))
        self.setup = self.label(self.home, '', 20, color=AMBER)
        self.banner = tk.Frame(self.content, bg=BG)
        banner_text = tk.Frame(self.banner, bg=BG)
        self.banner.columnconfigure(0, weight=1)
        banner_text.grid(row=0, column=0, sticky='new', padx=30, pady=14)
        self.banner_label = self.label(banner_text, '', 24, bold=True)
        self.banner_label.configure(width=1, anchor='w')
        self.banner_label.pack(anchor='w', fill='x')
        self.banner_programme = self.label(banner_text, '', 17, color=MUTED)
        self.banner_programme.configure(height=2, width=1, anchor='nw')
        self.banner_programme.pack(anchor='w', fill='x', pady=(7, 0))
        self.small_button(self.banner, '← Zenderlijst', self.go_home).grid(row=0, column=2, padx=30, pady=14)
        self.error = self.label(self.content, '', 25, color=AMBER)
        self.volume_label = self.label(self.content, '', 25, bold=True)
        self.panel = tk.Frame(self.content, bg=BG)
        self.panel_title = self.label(self.panel, '', 32, bold=True)
        self.panel_title.pack(anchor='w', padx=60, pady=(30, 10))
        self.panel_hint = self.label(self.panel, '', 17, color=MUTED)
        self.panel_hint.pack(anchor='w', padx=60, pady=(0, 15))
        self.panel_tabs = tk.Frame(self.panel, bg=BG)
        self.panel_tabs.pack(fill='x', padx=60, pady=(0, 12))
        self.recording_tabs = []
        for value, title in (('planned', 'Gepland'), ('saved', 'Opgenomen')):
            button = self.small_button(self.panel_tabs, title, lambda value=value: self.select_recording_tab(value))
            button.pack(side='left', padx=(0, 14))
            self.recording_tabs.append((value, button))
        self.panel_rows = tk.Frame(self.panel, bg=BG)
        self.panel_rows.pack(fill='both', expand=True, padx=60)
        self.small_button(self.panel, '← Terug naar zenders', self.go_home).pack(pady=20)
        self.small_button(self.banner, '● Opnemen', self.record_current).grid(row=0, column=1, padx=10, pady=14)
        self.epg_notice = tk.Frame(self.content, bg='#1c2c3a', highlightthickness=1,
                                   highlightbackground='#4a6072', padx=22, pady=16)
        self.epg_notice_heading = self.label(self.epg_notice, '', 16, color=AMBER, bold=True)
        self.epg_notice_heading.configure(bg='#1c2c3a', anchor='w')
        self.epg_notice_heading.pack(fill='x')
        self.epg_notice_title = self.label(self.epg_notice, '', 22, bold=True)
        self.epg_notice_title.configure(bg='#1c2c3a', anchor='w', justify='left')
        self.epg_notice_title.pack(fill='x', pady=(7, 0))
        self.watch_clock_until = 0
        self.watch_clock = self.label(self.content,'',26,bold=True)
        self.watch_clock.configure(bg=TILE,padx=18,pady=10)
        self.recording_zap_dialog = tk.Frame(self.content,bg=TILE,highlightthickness=2,
                                              highlightbackground=AMBER,padx=28,pady=24)
        self.recording_zap_text = self.label(self.recording_zap_dialog,'',23,bold=True)
        self.recording_zap_text.configure(bg=TILE,wraplength=int(650*self.scale),justify='left')
        self.recording_zap_text.pack(pady=(0,18))
        self.recording_zap_buttons = [self.small_button(self.recording_zap_dialog,label,
            lambda choice=i:self.confirm_recording_zap(choice)) for i,label in enumerate(
                ('Blijven kijken','Opname stoppen en zappen'))]
        for button in self.recording_zap_buttons:
            button.pack(side='left',padx=10)
        self.recording_progress = tk.Frame(self.content, bg=BG, padx=24, pady=12)
        self.recording_position = self.label(self.recording_progress, '', 18, color=WHITE)
        self.recording_position.pack(fill='x')
        self.recording_bar = tk.Canvas(self.recording_progress, height=12, bg=TILE,
                                       highlightthickness=0)
        self.recording_bar.pack(fill='x', pady=(8, 0))
        from .guide import GuideView
        self.guide_view = GuideView(self.content, self)
        self.programme_dialog = tk.Frame(self.content, bg=TILE, highlightthickness=2,
                                            highlightbackground=AMBER, padx=30, pady=25)
        self.programme_dialog_title = self.label(self.programme_dialog, '', 24, bold=True)
        self.programme_dialog_title.configure(bg=TILE, wraplength=int(650*self.scale))
        self.programme_dialog_title.pack(anchor='w', pady=(0, 18))
        self.programme_dialog_rows = tk.Frame(self.programme_dialog, bg=TILE)
        self.programme_dialog_rows.pack(fill='x')
        self.label(self.programme_dialog, '↑ ↓ Kiezen    OK Bevestigen    Terug Sluiten', 14, color=MUTED).pack(anchor='w', pady=(18, 0))
        self.cast_position = 0
        self.cast_ended = False
        self.cast_pairing_visible = False
        self.casting = YouTubeReceiver(self.root, Path(store.path).parent, self.cast_command, self.cast_notice)
        from .discover_tv import DiscoverTV
        self.discover = DiscoverTV(self, services)
        self.build_menu()
        self.root.bind('<Key>', self.key)
        self.root.bind('<KeyRelease>', self.release_seek)
        self.root.bind('<Motion>', self.programme_pointer_motion, add='+')
        self.root.bind('<FocusOut>', lambda event: self.reset_inputs())
        self.root.after(250, self.update_recording_progress)
        self.root.bind('<F11>', self.toggle_fullscreen)
        self.root.bind('<Control-q>', lambda e: self.root.destroy())
        self.root.protocol('WM_DELETE_WINDOW', self.root.destroy)
        self.root.bind('<Destroy>', lambda event: self.close_workers() if event.widget == self.root else None, add='+')
        self.refresh()
        self.tick()
        self.update_storage()
        self.root.after(100, self.poll_logos)
        self.root.after(1000, self.update_fps)
        self.root.after(100, self.poll_player)
        self.root.after(200, self.present)
        self.root.after(300, self.restore_view)
        self.root.after(250, self.check_display)

    def update_fps(self):
        if self.watching and self.player and self.display_settings['show_fps']:
            values = self.player.snapshot()
            fps = values.get('estimated-vf-fps')
            hz = values.get('display-fps')
            rate = f'{fps:.1f}' if isinstance(fps, (float, int)) else '—'
            refresh = f' · TV {hz:.0f} Hz' if isinstance(hz, (float, int)) else ''
            drops = values.get('frame-drop-count')
            dropped = f' · drops {drops}' if type(drops) is int else ''
            self.fps_label.configure(text=f'Video {rate} fps{refresh}{dropped}')
            self.fps_label.place(x=12, y=12)
            self.fps_label.lift()
        else:
            self.fps_label.place_forget()
        self.root.after(1000, self.update_fps)

    def apply_audio_output(self):
        if self.player:
            selected = self.store.setting('audio_device', 'auto')
            if selected != getattr(self.player, 'audio_output', 'auto'):
                try:
                    self.player.set_audio_output(selected, self.store.setting('audio_device_resolved', selected))
                except RuntimeError:
                    pass  # The next player will use the saved output.

    def check_display(self):
        self.apply_audio_output()
        settings = Display(self.store).settings()
        if any(settings.get(k, 0) != self.display_settings.get(k, 0) for k in ('overscan_x', 'overscan_y')):
            self.content.place_configure(x=settings['overscan_x'], y=settings['overscan_y'],
                                         width=-2*settings['overscan_x'], height=-2*settings['overscan_y'])
            self.display_settings.update(overscan_x=settings['overscan_x'], overscan_y=settings['overscan_y'])
        if settings != self.display_settings:
            self.restart_requested = True
            if self.player:
                self.player.close()
            future = getattr(self, 'player_future', None)
            if future is not None:
                def close_prepared(result):
                    try:
                        result.result().close()
                    except Exception:
                        pass
                future.add_done_callback(close_prepared)
            self.root.destroy()
            return
        self.root.after(250, self.check_display)

    def remember_view(self, screen, kind=None):
        navigation = getattr(self, 'navigation', None)
        if navigation:
            channel = self.channels[self.selected]['id'] if self.channels and self.selected < len(self.channels) else None
            try:
                saved = navigation.remember(screen, channel, kind)
            except sqlite3.Error:
                saved = False
            if not saved and not getattr(self, 'navigation_retry', None):
                self.navigation_retry = self.root.after(1000, self.flush_navigation)

    def flush_navigation(self):
        self.navigation_retry = None
        try:
            saved = self.navigation.flush()
        except sqlite3.Error:
            saved = False
        if not saved:
            self.navigation_retry = self.root.after(1000, self.flush_navigation)

    def restore_view(self):
        if not self.restore_pending:
            return
        self.restore_pending = False
        state = self.navigation.load(self.channels)
        if state['index'] is not None:
            self.selected = state['index']
            self.page = self.selected//10
            self.render()
        if state['screen'] == 'discover':
            self.discover.kind = state['kind']
            self.discover.show()
        elif state['screen'] == 'live':
            required = self.recordings.required_channel() if self.recordings else None
            index = next((i for i, c in enumerate(self.channels) if c['id'] == required['id']), None) if isinstance(required, dict) else state['index']
            if index is not None:
                self.choose(index)

    def present(self):
        # Map and focus after the window manager has processed the first layout.
        self.root.deiconify()
        self.root.lift()
        self.root.update_idletasks()
        self.root.focus_force()

    def icon(self, parent, kind, size):
        scale = size * self.scale / 50
        canvas = tk.Canvas(parent, width=50*scale, height=45*scale, bg=BG,
                           highlightthickness=0)
        def line(*points):
            canvas.create_line(*[point*scale for point in points], fill=WHITE,
                               width=max(2, 2.5*scale), capstyle='round', joinstyle='round')
        if kind == 'tv':
            canvas.create_rectangle(4*scale, 11*scale, 46*scale, 35*scale,
                                    outline=WHITE, width=max(2, 2.5*scale))
            line(15, 2, 25, 11, 35, 2)
            line(25, 35, 25, 42)
            line(16, 42, 34, 42)
        else:
            canvas.create_rectangle(5*scale, 8*scale, 45*scale, 38*scale,
                                    outline=MUTED, width=max(2, 2.5*scale))
            canvas.create_oval(12*scale, 13*scale, 38*scale, 27*scale,
                               outline=MUTED, width=max(2, 2*scale))
            line(10, 32, 29, 32)
            canvas.create_oval(35*scale, 30*scale, 39*scale, 34*scale,
                               outline='', fill=AMBER)
        return canvas

    def update_storage(self):
        status = self.recordings.storage() if self.recordings else {}
        text = f'{status["free"] / 1_000_000_000:.0f} GB vrij' if status.get('available') else 'Opslag niet bereikbaar'
        self.storage_label.configure(text=text)
        self.root.after(30000, self.update_storage)

    def cast_notice(self, event, code):
        if event == 'pairing' and self.cast_pairing_visible:
            self.show_error('YouTube cast · IPTV thuis\nTV-code: '+code+
                            '\nYouTube → Instellingen → Koppelen met tv-code')
        elif event in ('error', 'pairing-error', 'play-error'):
            if self.playing_cast:
                self.go_home()
            self.show_error('YouTube cast kon niet verbinden of afspelen. Probeer opnieuw.')
            self.root.after(7000, self.error.place_forget)

    def close_cast_pairing(self):
        self.cast_pairing_visible = False
        self.error.place_forget()

    def show_cast_pairing(self):
        self.cast_pairing_visible = True
        if self.casting.pair():
            self.show_error('Kies IPTV thuis via de castknop in YouTube.\nTV-code wordt opgehaald…')
        else:
            self.show_error('YouTube cast is nog niet beschikbaar. Probeer het later opnieuw.')

    def cast_command(self, message):
        command = message['command']
        if command == 'status':
            snapshot = self.player.snapshot() if self.player and self.playing_cast else {}
            return {'status': ('eof' if self.cast_ended else 'stopped') if not self.playing_cast else
                    'loading' if self.loading else 'paused' if snapshot.get('pause') else 'playing',
                    'position': snapshot.get('time-pos') or 0, 'duration': snapshot.get('duration') or 0,
                    'volume': {'level': self.volume, 'muted': self.muted}}
        if command == 'play':
            self.go_home()
            self.cast_ended = False
            self.cast_pairing_visible = False
            self.playing_cast = True
            self.playing_recording = 'youtube'
            self.cast_position = number(message.get('position', 0))
            self.watching = True
            self.home.place_forget()
            self.video.place(relx=0, rely=0, relwidth=1, relheight=1)
            self.video.lower()
            self.banner_label.configure(text='YouTube cast · IPTV thuis')
            self.banner_programme.configure(text='OK: pauze · Links/rechts: spoelen · ↓: kwaliteit / ondertiteling · Terug: cast stoppen')
            self.show_banner(10)
            self.cast_url = 'https://www.youtube.com/watch?v='+message['video']
            self.cast_restore_pause = None
            self.start_stream({'url': self.cast_url})
            return self.watching and self.playing_cast
        if not self.playing_cast:
            return command == 'stop'
        if command == 'stop':
            self.go_home()
            return True
        if not self.player:
            return False
        if command in ('pause', 'resume'):
            self.player.command('set_property', 'pause', command == 'pause')
        elif command == 'seek':
            self.player.command('seek', number(message['position']), 'absolute')
        elif command == 'volume':
            self.volume = round(number(message['volume']['level'], 100))
            self.muted = message['volume']['muted']
            self.player.command('set_property', 'volume', self.volume)
            self.player.command('set_property', 'mute', self.muted)
        return True

    def restore_cast_playback(self):
        if self.cast_position:
            self.player.command('seek', self.cast_position, 'absolute')
            self.cast_position = 0
        if getattr(self, 'cast_restore_pause', None) is not None:
            self.player.command('set_property', 'pause', self.cast_restore_pause)
            self.cast_restore_pause = None

    def cast_playback_menu(self):
        if not self.playing_cast:
            return
        params = self.player.snapshot().get('video-params') if self.player else None
        actual = ('nu '+str(params['w'])+'×'+str(params['h']) if isinstance(params,dict)
                  and all(type(params.get(k)) is int and params[k]>0 for k in ('w','h')) else 'beeld wordt bepaald')
        self.show_programme_actions('YouTube · Tijdens het kijken', [
            ('Videokwaliteit · '+actual, self.cast_quality_menu),
            ('Ondertiteling · '+self.cast_subtitle_label(), self.cast_subtitles_menu),
            ('Cast stoppen', self.go_home)])

    def cast_subtitle_label(self):
        if not getattr(self,'cast_subtitles',False):return 'Uit'
        if self.loading:return 'Laden…'
        return 'Aan' if self.player and subtitle_tracks(self.player.subtitle_tracks()) else 'Niet beschikbaar'

    def cast_subtitles_menu(self):
        if not self.playing_cast:return
        enabled=getattr(self,'cast_subtitles',False)
        track=preferred_track(self.player.subtitle_tracks()) if self.player else None
        note='Wordt opgehaald…' if self.loading else language_label(track) if track else 'Geen ondertitels beschikbaar bij deze video.'
        self.show_programme_actions('YouTube · Ondertiteling\n'+note,[
            ('Uit'+(' ✓' if not enabled else ''),lambda:self.choose_cast_subtitles(False)),
            ('Aan (automatisch)'+(' ✓' if enabled else ''),lambda:self.choose_cast_subtitles(True)),
            ('Terug',self.cast_playback_menu)])

    def choose_cast_subtitles(self, enabled):
        if type(enabled) is not bool or not self.playing_cast or not self.player:return
        if enabled!=getattr(self,'cast_subtitles',False):
            self.cast_subtitles=enabled
            self.save_cast_subtitles(enabled)
        self.apply_cast_subtitles()
        self.cast_playback_menu()

    def save_cast_subtitles(self, enabled, remaining=8):
        if enabled!=getattr(self,'cast_subtitles',False):return
        try:self.store.set_setting('youtube_subtitles','on' if enabled else 'off',timeout=0)
        except sqlite3.Error:
            if remaining:self.root.after(500,lambda:self.save_cast_subtitles(enabled,remaining-1))
            else:logging.getLogger('mijntv.stream').info('youtube_subtitles_preference_deferred')

    def apply_cast_subtitles(self):
        if not self.playing_cast or not self.player or self.loading:return
        enabled=getattr(self,'cast_subtitles',False)
        track=preferred_track(self.player.subtitle_tracks()) if enabled else None
        selected=track['id'] if track else 'no'
        state=(self.player.generation,enabled,selected)
        if state==getattr(self,'cast_subtitle_state',None):return
        try:
            self.player.command('set_property','sid',selected)
            self.player.command('set_property','sub-visibility',bool(track))
            self.cast_subtitle_state=state
        except (RuntimeError,OSError):
            logging.getLogger('mijntv.stream').info('youtube_subtitles_apply_deferred')

    def cast_quality_menu(self):
        if not self.playing_cast:
            return
        selected = quality(getattr(self, 'cast_quality', 'auto'))
        options = [(label+(' ✓' if value == selected else ''),
                    lambda value=value: self.choose_cast_quality(value)) for value, label in QUALITIES]
        options.append(('Terug', self.cast_playback_menu))
        params = self.player.snapshot().get('video-params') if self.player else None
        title = 'YouTube · Videokwaliteit'
        if isinstance(params, dict) and all(isinstance(params.get(k), int) and params[k]>0 for k in ('w','h')):
            title += ' · nu '+str(params['w'])+'×'+str(params['h'])
        self.show_programme_actions(title, options)

    def choose_cast_quality(self, selected):
        if (selected not in dict(QUALITIES) or not self.playing_cast or not self.player
                or not getattr(self, 'cast_url', None)):
            return
        if self.loading:
            self.show_error('Wacht tot de video geladen is voordat je de kwaliteit wijzigt.')
            return
        if selected == getattr(self, 'cast_quality', 'auto'):
            return
        snapshot = self.player.snapshot()
        self.cast_position = number(snapshot.get('time-pos') or 0)
        self.cast_restore_pause = snapshot.get('pause') is True
        self.cast_quality = selected
        try:
            self.store.set_setting('youtube_quality', selected)
        except sqlite3.Error:
            logging.getLogger('mijntv.stream').info('youtube_quality_preference_deferred')
        logging.getLogger('mijntv.stream').info('youtube_quality_changed quality=%s', selected)
        self.start_stream({'url': self.cast_url})

    @staticmethod
    def load_logos(requests, results, cache, scale, stop):
        try:
            from PIL import Image, ImageDraw, ImageOps
        except ImportError:
            return  # The text-only interface remains usable without Pillow.
        width, height = int(180*scale), int(85*scale)
        while not stop.is_set():
            url = requests.get()
            if url is None or stop.is_set():
                return
            try:
                data, _ = cache.get(url)
                with Image.open(io.BytesIO(data)) as source:
                    if source.width > 4096 or source.height > 4096:
                        raise ValueError('Logo te groot.')
                    logo = ImageOps.contain(source.convert('RGBA'), (width-24, height-20))
                badge = Image.new('RGBA', (width, height))
                ImageDraw.Draw(badge).rounded_rectangle((0, 0, width-1, height-1),
                                                        radius=12, fill='white')
                badge.alpha_composite(logo, ((width-logo.width)//2, (height-logo.height)//2))
                results.put((url, badge))
            except Exception:
                results.put((url, None))

    def poll_logos(self):
        changed = False
        while True:
            try:
                url, badge = self.logo_results.get_nowait()
            except queue.Empty:
                break
            self.logo_pending.discard(url)
            if badge is None:
                self.logo_retry[url] = time.monotonic() + 300
            else:
                from PIL import ImageTk
                self.logo_images[url] = ImageTk.PhotoImage(badge, master=self.root)
                changed = True
        if changed and not self.watching:
            self.render()
        self.root.after(100, self.poll_logos)

    def label(self, parent, text, size, color=WHITE, bold=False):
        return tk.Label(parent, text=text, bg=BG, fg=color, font=('DejaVu Sans', int(size*self.scale), 'bold' if bold else 'normal'), justify='left')

    def small_button(self, parent, text, command):
        return tk.Button(parent, text=text, command=command, font=('DejaVu Sans', int(17*self.scale)),
                         bg=TILE, fg=WHITE, activebackground='#304a5a', activeforeground=WHITE,
                         bd=0, padx=18, pady=10, takefocus=False)

    def live_preference(self):
        return getattr(self,'live_preferred_account','primary')

    def apply_live_preference(self, desired):
        previous=getattr(self,'live_preferred_account',desired)
        changed=previous!=desired or getattr(self,'live_preference_pending',False)
        self.live_preferred_account=desired
        if not changed:return
        if not self.watching or self.playing_recording or not self.channels:
            self.live_preference_pending=False
            return
        if self.recordings and self.recordings.required_channel():
            self.live_preference_pending=True
            return
        self.live_preference_pending=False
        channel=self.channels[self.selected]
        current=next((s for s in channel.get('sources',[]) if s['id']==getattr(self,'active_source_id',None)),None)
        candidate=next((s for s in channel.get('sources',[]) if s.get('account','primary')==desired),None)
        manager=getattr(self,'primary_return',None)
        if manager:
            manager.preferred=desired
            if current:manager.started(channel,current,time.monotonic())
        if not candidate or (current and current.get('account','primary')==desired):return
        self.recovery_pending=None;self.recovery_attempts=[];self.tried_sources=set()
        monitor=getattr(self,'buffer_health',None)
        if monitor is not None:monitor.new_session(time.monotonic())
        if self.player:self.player.stop_and_wait()
        if self.recordings:self.recordings.stop_view()
        self.active_source_id=candidate['id']
        logging.getLogger('mijntv.stream').info('stream_live_preference account=%s channel_id=%s',desired,channel['id'])
        self.start_stream(channel)

    def refresh(self):
        old_id = self.channels[self.selected]['id'] if self.channels and self.selected < len(self.channels) else None
        self.channels = self.store.favorites(playback=True)
        self.selected = next((i for i,c in enumerate(self.channels) if c['id']==old_id), min(self.selected, max(0,len(self.channels)-1)))
        self.page = self.selected // 10
        self.apply_live_preference(preferred_live(self.store))
        if not self.watching:
            self.render()
        if self.watching and not self.playing_recording:
            self.update_programme()
        if self.panel_mode == 'guide':
            self.refresh_guide_state()
        if self.panel_mode == 'recordings':
            old_recording = self.panel_items[self.panel_selected]['id'] if self.panel_items else None
            self.panel_items = self.recording_items()
            self.panel_selected = next((i for i, item in enumerate(self.panel_items) if item['id'] == old_recording),
                                       min(self.panel_selected, max(0, len(self.panel_items)-1)))
            self.render_panel()
        if self.menu_open:
            self.render_menu()
        self.root.after(5000, self.refresh)

    def programme_text(self):
        if not self.channels:
            return 'Selecteer een zender en druk op OK.'
        guide = self.channels[self.selected].get('epg') or {}
        lines = []
        for key, label in [('now', 'Nu'), ('next', 'Straks')]:
            programme = guide.get(key)
            if programme:
                start = time.strftime('%H:%M', time.localtime(programme['start']))
                end = time.strftime('%H:%M', time.localtime(programme['end']))
                title = programme['title']
                title = title[:97] + '…' if len(title) > 100 else title
                lines.append(f'{label}: {start}–{end}  {title}')
            elif key == 'now':
                lines.append('Nu: geen programmagegevens beschikbaar')
        return '\n'.join(lines)

    def update_programme(self):
        text = self.programme_text()
        self.subtitle.configure(text=text, wraplength=0)
        self.banner_programme.configure(text=text, wraplength=0)

    def render(self):
        self.update_programme()
        page_size = 6 if self.menu_open else 10
        columns = 3 if self.menu_open else 5
        page = self.selected // page_size
        for i,b in enumerate(self.buttons):
            index = page*page_size+i
            if i < page_size and index < len(self.channels):
                channel = self.channels[index]
                url = channel.get('logo') or ''
                image = self.logo_images.get(url)
                if (url and image is None and url not in self.logo_pending and
                        time.monotonic() >= self.logo_retry.get(url, 0)):
                    self.logo_pending.add(url)
                    self.logo_requests.put(url)
                background = '#304a5a' if index == self.selected else TILE
                b.configure(text='', image='', state='normal',
                            highlightbackground=AMBER if index == self.selected else TILE, bg=background)
                self.tile_logos[i].configure(image=image or '', bg=background)
                self.tile_titles[i].configure(
                    text=f'{index+1:02d} · {channel["label"]}' + ('' if channel['available'] else '\nNiet beschikbaar'),
                    bg=background,
                    wraplength=max(80, int(((self.home.winfo_width() if self.home.winfo_width() > 1
                                            else self.screen_width * (1-self.display_settings['margin']/50))-100)/columns-46)))
                b.grid()
            else:
                b.grid_remove()
        pages = max(1, math.ceil(len(self.channels)/page_size))
        self.page_label.configure(text=f'Pagina {page+1} van {pages}')
        self.previous.configure(state='normal' if self.page else 'disabled')
        self.next.configure(state='normal' if self.page+1<pages else 'disabled')
        if not self.channels:
            text = ('Stel je zenders in via het beheer.\n'
                    'Het beheeradres staat onderaan het zijmenu.\nGebruikersnaam: admin')
            if self.bootstrap:
                text += f'\nEerste beheerwachtwoord: {self.bootstrap}'
            else:
                text += '\nGebruik je ingestelde beheerwachtwoord.'
            self.setup.configure(text=text)
            self.setup.pack(before=self.tiles, anchor='w', padx=60, pady=15)
        else:
            self.setup.pack_forget()

    @staticmethod
    def rounded_box(canvas, x, y, box_width, box_height, radius, **options):
        points = (x+radius, y, x+box_width-radius, y, x+box_width, y, x+box_width, y+radius,
                  x+box_width, y+box_height-radius, x+box_width, y+box_height, x+box_width-radius, y+box_height,
                  x+radius, y+box_height, x, y+box_height, x, y+box_height-radius, x, y+radius, x, y)
        return canvas.create_polygon(points, smooth=True, splinesteps=24, **options)

    def build_menu(self):
        self.menu_color = '#0e1e32'
        self.menu = tk.Frame(self.content, bg=self.menu_color)
        tk.Frame(self.menu, bg='#29415b', width=1).pack(side='right', fill='y')
        title = self.label(self.menu, 'IPTV thuis', 33, bold=True)
        title.configure(bg=self.menu_color)
        title.pack(anchor='w', padx=int(34*self.scale), pady=(int(32*self.scale), int(42*self.scale)))
        self.menu_buttons = []
        for index in range(4):
            card = tk.Canvas(self.menu, bg=self.menu_color, height=int(100*self.scale),
                             highlightthickness=0, takefocus=False, cursor='hand2')
            card.pack(fill='x', padx=int(18*self.scale), pady=int(7*self.scale))
            card.bind('<Button-1>', lambda event, index=index: self.menu_choose(index))
            card.bind('<Configure>', lambda event, index=index: self.draw_menu_card(self.menu_buttons[index], index))
            self.menu_buttons.append(card)
        tk.Frame(self.menu, bg='#29415b', height=1).pack(fill='x', padx=int(34*self.scale), pady=int(25*self.scale))
        self.menu_hint = self.label(self.menu, '', 17, color='#9fb6d2')
        self.menu_hint.configure(bg=self.menu_color, anchor='w')
        self.menu_hint.pack(anchor='w', fill='x', padx=int(34*self.scale))
        self.menu_footer = tk.Frame(self.menu, bg=self.menu_color)
        self.menu_footer.pack(side='bottom', fill='x', padx=int(24*self.scale), pady=int(15*self.scale))
        close = self.small_button(self.menu_footer, '← Sluiten', self.close_menu)
        close.configure(bg=self.menu_color, activebackground='#20364f', fg=MUTED, relief='flat')
        close.pack(side='left', anchor='sw')
        self.menu_network = self.label(self.menu_footer, '', 13, color='#9fb6d2')
        self.menu_network.configure(bg=self.menu_color, anchor='w')
        self.menu_network.pack(side='left', fill='x', expand=True, padx=(int(14*self.scale), 0))
        self.menu_network.bind('<Configure>', lambda event:
            self.menu_network.configure(wraplength=max(1, event.width)))
        hint = self.label(self.menu, '↑ ↓  Kiezen     OK  Openen\nTerug / Menu  Sluiten', 15, color='#b3c4d8')
        hint.configure(bg=self.menu_color)
        hint.pack(side='bottom', anchor='w', padx=int(34*self.scale), pady=int(12*self.scale))

    def draw_menu_card(self, card, index):
        card.delete('all')
        width, height = card.winfo_width(), card.winfo_height()
        if width < 10 or height < 10:
            return
        scale = self.scale
        selected = index == self.menu_selected
        x, y, radius = 5*scale, 5*scale, 12*scale
        if selected:
            self.rounded_box(card, 1*scale, 1*scale, width-2*scale, height-2*scale,
                             radius+4*scale, fill='#283348', outline='')
        self.rounded_box(card, x, y, width-2*x, height-2*y, radius,
                         fill='#443725' if selected else self.menu_color,
                         outline='#ffce66' if selected else '', width=3*scale)
        color = '#ffda83' if selected else WHITE
        # Draw consistent line icons instead of relying on installed symbol fonts.
        cx, cy = 40*scale, height/2
        def line(*points):
            card.create_line(*points, fill=color, width=2.5*scale, capstyle='round', joinstyle='round')
        if index == 0:
            card.create_rectangle(cx-17*scale, cy-14*scale, cx+17*scale, cy+9*scale,
                                  outline=color, width=2.5*scale)
            line(cx, cy+9*scale, cx, cy+16*scale)
            line(cx-9*scale, cy+16*scale, cx+9*scale, cy+16*scale)
        elif index == 1:
            card.create_oval(cx-17*scale, cy-17*scale, cx+17*scale, cy+17*scale,
                             outline=color, width=2.5*scale)
            card.create_oval(cx-6*scale, cy-6*scale, cx+6*scale, cy+6*scale,
                             outline='', fill=color)
        elif index == 3:
            card.create_rectangle(cx-18*scale, cy-13*scale, cx+18*scale, cy+13*scale,
                                  outline=color, width=2.5*scale)
            card.create_polygon(cx-4*scale,cy-7*scale,cx+7*scale,cy,cx-4*scale,cy+7*scale,fill=color)
        else:
            card.create_rectangle(cx-16*scale, cy-14*scale, cx+16*scale, cy+17*scale,
                                  outline=color, width=2.5*scale)
            line(cx-16*scale, cy-5*scale, cx+16*scale, cy-5*scale)
            for offset in (-8, 8):
                line(cx+offset*scale, cy-19*scale, cx+offset*scale, cy-10*scale)
            for col in (-8, 0, 8):
                for row in (2, 10):
                    card.create_rectangle(cx+col*scale-1.5*scale, cy+row*scale-1.5*scale,
                                          cx+col*scale+1.5*scale, cy+row*scale+1.5*scale,
                                          outline='', fill=color)
        title = ('Zenders', 'Opnames', 'Terugkijken', 'Ontdekken')[index]
        card.create_text(80*scale, cy, text=title, anchor='w', justify='left',
                         fill=WHITE, font=('DejaVu Sans', int(23*scale)),
                         width=max(40, width-100*scale))

    def toggle_menu(self):
        self.restore_pending = False
        if self.menu_open:
            self.close_menu()
            return
        self.menu_open = True
        discover_visible = bool(getattr(self, 'discover', None) and self.discover.visible)
        self.menu_selected = 3 if discover_visible else {'recordings': 1, 'guide': 2}.get(self.panel_mode, 0)
        self.menu.place(relx=0, rely=0, relwidth=.32, relheight=1)
        self.menu.lift()
        if not self.watching and not self.panel_mode and not discover_visible:
            self.layout_home()
        self.render_menu()

    def close_menu(self):
        self.menu_open = False
        self.menu.place_forget()
        if not self.watching and not self.panel_mode and not (getattr(self, 'discover', None) and self.discover.visible):
            self.layout_home()

    def layout_home(self):
        columns = 3 if self.menu_open else 5
        self.home.place(relx=.32 if self.menu_open else 0, rely=0,
                        relwidth=.68 if self.menu_open else 1, relheight=1)
        for button in self.buttons:
            button.grid_remove()
        for col in range(5):
            self.tiles.columnconfigure(col, weight=1 if col < columns else 0,
                                       uniform='channels' if col < columns else '')
        for index, button in enumerate(self.buttons):
            if index < (6 if self.menu_open else 10):
                button.grid_configure(row=index//columns, column=index%columns)
            else:
                button.grid_remove()
        self.root.update_idletasks()
        self.render()

    def render_menu(self):
        addresses = local_admin_urls(self.port)
        self.menu_network.configure(text='Beheer op dit netwerk\n'+('\n'.join(addresses) if addresses else 'Geen lokaal IPv4-adres beschikbaar'))
        for index, button in enumerate(self.menu_buttons):
            self.draw_menu_card(button, index)
        channel = self.channels[self.selected]['label'] if self.channels else 'Geen zender geselecteerd'
        self.menu_hint.configure(text='Voor de geselecteerde zender:\n' + channel
                                 if self.menu_selected == 2 else 'Films, series en YouTube\nop jouw moment.' if self.menu_selected == 3 else 'Opnames en terugkijken\nvanuit elke zender bereikbaar.',
                                 wraplength=int(290*self.scale))

    def menu_choose(self, index=None):
        self.restore_pending = False
        if index is not None:
            self.menu_selected = index
        self.close_menu()
        if self.menu_selected == 0:
            self.go_home()
        elif self.menu_selected == 3:
            if not self.discover.visible:
                self.discover.show()
        else:
            self.open_panel('recordings' if self.menu_selected == 1 else 'guide')

    def record_current(self):
        if not self.recordings or not self.channels or self.playing_recording:
            return
        try:
            self.recordings.schedule(self.channels[self.selected]['id'])
            self.show_error('Opname ingepland. Bekijk de status bij Opnames.')
            self.root.after(3000, self.error.place_forget)
        except (ValueError, OSError) as error:
            self.show_error(str(error) if isinstance(error, ValueError) else 'Opslag niet bereikbaar.')

    def recording_items(self):
        rows = self.recordings.list()
        if self.recording_filter == 'planned':
            return sorted((row for row in rows if row['state'] in ('queued', 'recording')), key=lambda row: row['start'])
        return [row for row in rows if row['state'] not in ('queued', 'recording') and
                (row['state'] != 'cancelled' or row['playable'])]

    def select_recording_tab(self, value):
        self.recording_filter = value
        self.panel_items, self.panel_selected = self.recording_items(), 0
        self.render_panel()

    def guide_plans(self):
        return [row for row in self.recordings.list() if row['channel_id'] == self.panel_channel and row['state'] in ('queued', 'recording')]

    def refresh_guide_state(self):
        now = time.time()
        for item in self.panel_items:
            days = item.get('archive_days', 0)
            item['archive'] = bool(days and item['end'] <= now and item['start'] >= now-days*86400)
        self.guide_view.plans = self.guide_plans()
        self.guide_view.highlight()

    def open_panel(self, mode):
        if not self.recordings:
            return
        if mode == 'guide' and not self.channels:
            self.show_error('Voeg eerst zenders toe via de beheerpagina.')
            return
        self.go_home()
        self.panel_mode, self.panel_selected = mode, 0
        if mode == 'guide':
            self.panel_channel = self.channels[self.selected]['id']
            self.panel_items = self.recordings.catchup.local_guide(self.channels[self.selected])
            self.show_guide_items(self.panel_items, 'Programmagegevens worden opgehaald…')
            self.guide_view.place(relx=0, rely=0, relwidth=1, relheight=1)
            self.guide_view.lift()
            generation = self.guide_generation
            channel_id = self.panel_channel
            future = Future()
            provider = self.recordings.catchup
            def fetch():
                try:
                    future.set_result(provider.guide(channel_id))
                except Exception as error:
                    future.set_exception(error)
            threading.Thread(target=fetch, daemon=True).start()
            self.root.after(100, lambda: self.poll_guide(future, generation))
        else:
            rows = self.recordings.list()
            self.recording_filter = 'saved' if any(row['playable'] for row in rows) else 'planned' if any(row['state'] in ('queued', 'recording') for row in rows) else 'saved'
            self.panel_items = self.recording_items()
            self.panel_title.configure(text='Mijn opnames')
            self.panel_hint.configure(text='↑ ↓ Kiezen · ← → Gepland / Opgenomen · OK: afspelen / geplande opname annuleren')
            self.panel.place(relx=0, rely=0, relwidth=1, relheight=1)
            self.panel.lift()
            self.render_panel()

    def show_guide_items(self, items, notice=''):
        self.panel_items = items
        previous = self.guide_return
        index = next((i for i, item in enumerate(items) if previous == (self.panel_channel, item['start'])), None)
        if index is None:
            index = next((i for i, item in enumerate(items) if item['end'] > time.time()), max(0, len(items)-1))
        self.panel_selected = index
        self.guide_view.set_items(items, index, self.guide_plans(), notice)

    def poll_guide(self, future, generation):
        if generation != self.guide_generation or self.panel_mode != 'guide':
            return
        if not future.done():
            self.root.after(100, lambda: self.poll_guide(future, generation))
            return
        # Preserve a row the viewer selected while the background request was loading.
        if self.panel_items:
            self.guide_return = (self.panel_channel, self.panel_items[self.panel_selected]['start'])
        try:
            result = future.result()
            self.show_guide_items(result['programmes'], result['notice'])
        except Exception:
            self.show_guide_items(self.panel_items, 'De provider is niet bereikbaar. De bestaande gids blijft beschikbaar.')

    def show_programme_actions(self, title, choices):
        self.programme_actions, self.programme_action_selected = choices, 0
        self.programme_dialog_title.configure(text=title)
        for widget in self.programme_dialog_rows.winfo_children():
            widget.destroy()
        for index, (label, callback) in enumerate(choices):
            button = self.small_button(self.programme_dialog_rows, label,
                                       lambda index=index: self.confirm_programme_action(index))
            button.configure(anchor='w', width=30)
            button.pack(fill='x', pady=5)
        self.render_programme_actions()

    def render_programme_actions(self):
        for index, button in enumerate(self.programme_dialog_rows.winfo_children()):
            selected = index == self.programme_action_selected
            button.configure(bg=AMBER if selected else '#304453', fg=BG if selected else WHITE,
                             activebackground=AMBER if selected else '#304453', activeforeground=BG if selected else WHITE)
        self.programme_dialog.place(relx=.5, rely=.5, anchor='center')
        self.programme_dialog.lift()
        self.align_programme_pointer()

    def align_programme_pointer(self):
        # Some remotes send arrows as keys but OK as mouse button 1. Keep that
        # click over the selected action until the user actually moves a mouse.
        if not getattr(self,'programme_pointer_navigation',False):
            return
        self.programme_dialog.update_idletasks()
        buttons = self.programme_dialog_rows.winfo_children()
        if not buttons or not 0<=self.programme_action_selected<len(buttons):
            return
        button = buttons[self.programme_action_selected]
        if not button.winfo_ismapped():
            return
        x,y = button.winfo_width()//2,button.winfo_height()//2
        self.programme_pointer_target = (button.winfo_rootx()+x,button.winfo_rooty()+y)
        self.programme_pointer_warping = True
        button.event_generate('<Motion>',warp=True,x=x,y=y)
        self.root.after_idle(self.finish_programme_pointer_warp)

    def finish_programme_pointer_warp(self):
        self.programme_pointer_warping = False
        self.programme_pointer_motion(None)

    def programme_pointer_motion(self, event):
        target = getattr(self,'programme_pointer_target',None)
        if (not getattr(self,'programme_pointer_navigation',False) or target is None
                or getattr(self,'programme_pointer_warping',False)):
            return
        current = self.root.winfo_pointerxy()
        if abs(current[0]-target[0])+abs(current[1]-target[1])>4:
            self.programme_pointer_navigation = False
            self.programme_pointer_target = None

    def close_programme_actions(self):
        self.programme_actions = None
        if hasattr(self, 'programme_dialog'):
            self.programme_dialog.place_forget()

    def confirm_programme_action(self, index=None):
        if not self.programme_actions:
            return
        callback = self.programme_actions[self.programme_action_selected if index is None else index][1]
        self.close_programme_actions()
        try:
            callback()
        except (ValueError, OSError) as error:
            self.show_error(str(error) if isinstance(error, ValueError) else 'Opname of uitzending niet bereikbaar.')
            self.root.after(4000, self.error.place_forget)

    def watch_guide_live(self):
        item = self.panel_items[self.panel_selected]
        self.guide_return = (self.panel_channel, item['start'])
        index = next((i for i, channel in enumerate(self.channels) if channel['id'] == self.panel_channel), None)
        if index is None:
            raise ValueError('Deze zender staat niet meer in je favorieten.')
        self.go_home()
        self.choose(index)

    def cancel_panel_recording(self, item):
        self.recordings.cancel(item['id'])
        self.panel_items = self.recording_items()
        self.panel_selected = min(self.panel_selected, max(0, len(self.panel_items)-1))
        self.render_panel()

    def play_recorded_item(self, item):
        path = self.recordings.playback(item['id'])
        self.panel.place_forget()
        self.panel_mode = None
        self.home.place_forget()
        self.watching = True
        self.playing_recording = item['id']
        self.banner_label.configure(text=item['title'])
        self.banner_programme.configure(text='OK: pauze · Links/rechts: spoelen · Vasthouden: sneller · Terug: opnames')
        self.show_banner(60)
        self.start_stream({'url': str(path)})

    def toggle_guide_recording(self):
        if not self.panel_items:
            return
        item = self.panel_items[self.panel_selected]
        if phase(item) == 'past':
            self.show_error('Afgelopen uitzendingen kun je terugkijken als ze nog in het providerarchief staan.')
        else:
            planned = self.guide_view.plan(item)
            try:
                if planned and planned['state'] == 'queued':
                    self.recordings.cancel(planned['id'])
                    message = 'Geplande opname geannuleerd.'
                elif planned:
                    self.recordings.cancel(planned['id'])
                    message = 'Opname wordt gestopt. Het opgenomen deel blijft bewaard.'
                else:
                    self.recordings.schedule(self.panel_channel, item['start'])
                    if phase(item) == 'current':
                        self.watch_guide_live()
                        message = 'Het resterende deel wordt opgenomen.'
                    else:
                        message = 'Opname gepland. Je vindt hem onder Opnames → Gepland.'
                self.refresh_guide_state()
                self.show_error(message)
            except (ValueError, OSError) as error:
                self.show_error(str(error) if isinstance(error, ValueError) else 'Opslag niet bereikbaar.')
        self.root.after(3500, self.error.place_forget)

    def play_catchup(self, item):
        try:
            # Metadata checks do not open a stream. The recorder guard is checked again
            # under its lock immediately before mpv opens the archive connection.
            if isinstance(self.recordings.required_channel(), dict):
                raise ValueError('Er loopt een opname op dit account. Terugkijken is daarna weer beschikbaar.')
            url = self.recordings.catchup.playback_url(self.panel_channel, item['start'])
            self.guide_return = (self.panel_channel, item['start'])
            self.playing_catchup = dict(item)
            self.playing_recording = 'catchup'
            self.watching = True
            self.panel_mode = None
            self.guide_generation += 1
            self.guide_view.place_forget()
            self.home.place_forget()
            self.banner_label.configure(text='Terugkijken · '+item['title'])
            self.banner_programme.configure(text='OK: pauze · Links/rechts: spoelen · Terug: terugkijkgids')
            self.show_banner(60)
            self.start_stream({'url': url})
        except ValueError as error:
            self.show_error(str(error))
            self.root.after(4000, self.error.place_forget)

    def render_panel(self):
        if self.panel_mode == 'guide':
            self.guide_view.selected = self.panel_selected
            self.guide_view.highlight()
            self.guide_view.reveal()
            return
        for value, button in self.recording_tabs:
            button.configure(fg=AMBER if value == self.recording_filter else MUTED, bg='#304453' if value == self.recording_filter else TILE)
        for widget in self.panel_rows.winfo_children():
            widget.destroy()
        if not self.panel_items:
            self.label(self.panel_rows, 'Nog geen opnames.' if self.panel_mode == 'recordings' else 'Geen programmagids beschikbaar voor deze zender.', 22).pack(pady=30)
        page = self.panel_selected // 6
        for index in range(page*6, min(len(self.panel_items), page*6+6)):
            item = self.panel_items[index]
            stamp = time.strftime('%d-%m %H:%M', time.localtime(item['start']))
            subtitle = item['channel'] + ' · ' + item['status'] if self.panel_mode == 'recordings' else time.strftime('Tot %H:%M', time.localtime(item['end']))
            button = self.small_button(self.panel_rows, stamp + ' · ' + item['title'] + '\n' + subtitle,
                                       lambda index=index: self.panel_choose(index))
            button.configure(anchor='w', justify='left', wraplength=max(300, self.content.winfo_width()-180),
                             bg='#304a5a' if index == self.panel_selected else TILE,
                             fg=AMBER if index == self.panel_selected else WHITE)
            button.pack(fill='x', pady=5)

    def panel_choose(self, index=None):
        if index is not None:
            self.panel_selected = index
        if not self.panel_items:
            return
        item = self.panel_items[self.panel_selected]
        try:
            if self.panel_mode == 'guide':
                if phase(item) == 'past':
                    self.play_catchup(item)
                elif phase(item) == 'current':
                    self.toggle_guide_recording()
                else:
                    self.toggle_guide_recording()
            elif item['state'] == 'queued':
                self.recordings.cancel(item['id'])
                self.panel_items = self.recording_items()
                self.panel_selected = min(self.panel_selected, max(0, len(self.panel_items)-1))
                self.render_panel()
            elif item['state'] == 'recording':
                choices = [('Verder opnemen', lambda: None),
                           ('Opname stoppen', lambda: self.cancel_panel_recording(item))]
                if item['playable']:
                    choices.append(('Opgenomen deel afspelen', lambda: self.play_recorded_item(item)))
                self.show_programme_actions(item['title'], choices)
            elif item['playable']:
                self.play_recorded_item(item)
            else:
                self.show_error(item['error'] or 'Deze opname is nog niet beschikbaar om af te spelen.')
        except (ValueError, OSError) as error:
            self.show_error(str(error) if isinstance(error, ValueError) else 'Opname niet bereikbaar.')

    def change_page(self, delta):
        if self.menu_open or not self.channels:
            return
        page = max(0, min(math.ceil(len(self.channels)/10)-1, self.page+delta))
        self.selected = min(page*10+self.selected%10, len(self.channels)-1)
        self.page = page
        self.render()

    def choose(self, index):
        monitor = getattr(self, 'buffer_health', None)
        if monitor is not None: monitor.new_session(time.monotonic())
        self.player_start_failures = 0
        self.restore_pending = False
        if getattr(self, 'primary_return', None): self.primary_return.cancel()
        if self.menu_open or index >= len(self.channels):
            return
        channel = self.channels[index]
        if not channel['available']:
            self.show_error('Deze zender is niet beschikbaar. Kies een andere zender.')
            return
        required = self.recordings.required_channel() if self.recordings else None
        if isinstance(required,dict) and required['id'] != channel['id']:
            self.recording_zap_target = channel['id']
            self.recording_zap_choice = 0
            self.recording_zap_text.configure(text=f'Opname bezig op {required["label"]}\n\n'
                'Met dit account kun je tijdens de opname geen andere zender kijken.')
            self.render_recording_zap()
            return
        self.epg_notice.place_forget()
        self.epg_notice_key = None
        self.loading = False
        self.recovery_pending = None
        self.active_source_id = None
        self.tried_sources = set()
        if index != self.selected:
            self.recovery_attempts = []
        self.selected, self.page = index, index//10
        self.remember_view('live')
        self.watching = True
        self.playing_recording = None
        self.playing_catchup = None
        self.error.place_forget()
        self.home.place_forget()
        self.banner.lift()
        self.banner_label.configure(text=f'{index+1} · {channel["label"]}   —   Verbinden…')
        self.update_programme()
        self.show_banner(60)
        if self.pending_zap:
            self.root.after_cancel(self.pending_zap)
        self.pending_zap = self.root.after(350, lambda: self.start_stream(channel))

    def start_stream(self, channel):
        if getattr(self, 'primary_return', None): self.primary_return.cancel()
        self.pending_zap = None
        self.loading = False
        stage = 'player_init'
        try:
            if self.player and self.player.process.poll() is not None:
                self.player.close()
                self.player = None
            if not self.player:
                future = getattr(self, 'player_future', None)
                if future is None:
                    future = self.player_future = Future()
                    window_id = self.video.winfo_id()
                    decoder = getattr(self, 'display_settings', {}).get('decoder', 'auto')
                    hwdec = 'no' if decoder == 'software' else 'auto-safe'
                    def create_player():
                        try:
                            future.set_result(Player(window_id, hwdec=hwdec))
                        except Exception as error:
                            future.set_exception(error)
                    threading.Thread(target=create_player, daemon=True).start()
                if not future.done():
                    # Keep Tk free to accept more zap presses while mpv connects.
                    self.pending_zap = self.root.after(50, lambda: self.start_stream(channel))
                    return
                self.player_future = None
                self.player = future.result()
                stage = 'player_control'
                self.player.command('set_property', 'volume', self.volume)
                self.player.command('set_property', 'mute', self.muted)
            stage = 'source_selection'
            if not self.playing_recording:
                sources = channel.get('sources') or [channel]
                from .account_health import usable
                sources=[source for source in sources if usable(self.store,source.get('account','primary'))]
                if not sources:raise ValueError('Geen actief kijkaccount beschikbaar. Controleer de accountstatus in het beheer.')
                policy=self.recovery_policy();now=time.monotonic()
                ready=policy.available(self.channels[self.selected].get('id'),sources,now)
                if not ready:
                    due=policy.next_available(self.channels[self.selected].get('id'),sources,now)
                    self.loading=False;self.defer_recovery('source_cooldown',None,due)
                    self.show_error('De zenderbronnen herstellen. Nieuwe poging over '+str(max(1,math.ceil(due-now)))+' seconden…')
                    return
                sources=ready
                source = next((item for item in sources if item.get('id') == getattr(self, 'active_source_id', None)), sources[0])
                self.source_health = None
                self.source_healthy_since = None
                self.active_source_id = source.get('id')
                self.tried_sources.add(source.get('id'))
                channel = source
            self.source_attempt_serial=getattr(self,'source_attempt_serial',0)+1
            self.apply_audio_output()
            self.player.watchdog_enabled = not self.playing_recording
            logging.getLogger('mijntv.stream').info('stream_start channel_index=%s', self.selected)
            stage = 'stream_prepare'
            url = self.recordings.viewing_url(self.channels[self.selected],channel) if self.recordings and not self.playing_recording else channel['url']
            if self.recordings and not self.playing_recording:
                source_id=self.recordings.viewing_source_id()
                if source_id:
                    self.active_source_id=source_id
                    self.tried_sources.add(source_id)
                self.playing_stream_token=self.recordings.viewing_token()
            stage = 'player_load'
            if getattr(self, 'playing_cast', False):
                self.player.command('set_property', 'ytdl-format', format_selector(getattr(self, 'cast_quality', 'auto')))
            if getattr(self, 'playing_catchup', None):
                with self.recordings.lock:
                    self.recordings.reserve_archive(self.player.stop_and_wait)
                    self.player.play(url)
            elif self.playing_recording == 'vod':
                with self.recordings.lock:
                    self.discover.native.verify()
                    self.player.play(url)
            else:
                proxy = self.store.setting('youtube_proxy','') if getattr(self,'playing_cast',False) else ''
                if getattr(self,'playing_cast',False):
                    self.player.play(url,proxy=proxy if isinstance(proxy,str) else '',youtube=True)
                elif isinstance(proxy,str) and proxy:
                    self.player.play(url,proxy=proxy)
                else:
                    self.player.play(url)
            if getattr(self, 'primary_return', None) and not self.playing_recording:
                current = next((s for s in self.channels[self.selected].get('sources', [])
                                if s['id'] == self.active_source_id), channel)
                self.primary_return.preferred=self.live_preference()
                self.primary_return.started(self.channels[self.selected], current, time.monotonic())
            self.root.focus_force()
            self.loading_started = time.monotonic()
            self.loading = True
            source = next((s for s in self.channels[self.selected].get('sources', [])
                           if s.get('id') == self.active_source_id), channel) if not self.playing_recording else {}
            logging.getLogger('mijntv.stream').info(
                'stream_loading channel_index=%s account=%s source_id=%s startup_retries=%s',
                self.selected, source.get('account', 'primary') if not self.playing_recording else 'local',
                source.get('id'), getattr(self, 'player_start_failures', 0))
            self.player_start_failures = 0
        except ValueError as error:
            self.loading = False
            if self.playing_recording == 'vod':
                self.discover.stop(error=str(error))
                return
            if self.recordings and isinstance(self.recordings.required_channel(),dict):
                self.recording_recovery_needed=True
            self.show_error(str(error))
        except (RuntimeError, OSError) as error:
            self.retry_player_start(channel, stage, error)

    def retry_player_start(self, channel, stage, error):
        # mpv/IPC/socket setup errors are local failures, not evidence that the
        # selected provider source is broken. Never invent a stream timeout.
        self.loading = False
        self.recovery_pending = None
        self.player_start_failures = getattr(self, 'player_start_failures', 0)+1
        logging.getLogger('mijntv.stream').info(
            'player_start_failed stage=%s attempt=%s error_type=%s channel_index=%s',
            stage, self.player_start_failures, type(error).__name__, self.selected)
        if self.player:
            try:
                self.player.close()
            except (RuntimeError, OSError):
                pass
            self.player = None
        if self.player_start_failures <= 2:
            self.show_error('Videospeler wordt klaargezet…')
            # Keep the whole favorite so the selected source remains available;
            # recordings/VOD already carry a private, direct playback address.
            target = self.channels[self.selected] if not self.playing_recording else channel
            self.pending_zap = self.root.after(self.player_start_failures*1000,
                                               lambda: self.start_stream(target))
        else:
            message = 'De videospeler kon niet starten. Ga terug en kies de zender of video opnieuw.'
            if self.playing_recording == 'vod':
                self.discover.stop(error=message)
            else:
                self.show_error(message)

    def zap(self, delta):
        available = [i for i,c in enumerate(self.channels) if c['available']]
        if not available:
            self.go_home()
            return
        if self.selected in available:
            i = (available.index(self.selected)+delta) % len(available)
        else:
            i = 0
        self.choose(available[i])

    def go_home(self):
        monitor = getattr(self, 'buffer_health', None)
        if monitor is not None: monitor.new_session(time.monotonic())
        self.player_start_failures = 0
        self.restore_pending = False
        discover = getattr(self, 'discover', None)
        if discover:
            if discover.playing:
                discover.stop()
            discover.hide()
        if getattr(self, 'primary_return', None): self.primary_return.cancel()
        self.close_programme_actions()
        self.playing_cast = False
        self.cast_url = None
        self.cast_restore_pause = None
        self.cast_ended = False
        self.cast_pairing_visible = False
        if getattr(self, 'playing_catchup', None) and self.player:
            try:
                self.player.stop_and_wait()
            except RuntimeError:
                pass
        self.playing_catchup = None
        self.guide_generation += 1
        self.guide_view.place_forget()
        if self.recordings:
            self.recordings.release_archive()
        self.reset_seek()
        self.seek_visible_until = 0
        self.recording_progress.place_forget()
        self.watch_clock_until=0
        if hasattr(self,'watch_clock'):
            self.watch_clock.place_forget()
        self.close_recording_zap()
        self.epg_notice.place_forget()
        self.epg_notice_key = None
        if self.pending_zap:
            self.root.after_cancel(self.pending_zap)
            self.pending_zap = None
        self.watching = False
        self.recovery_pending = None
        self.playing_recording = None
        self.panel_mode = None
        self.close_menu()
        self.panel.place_forget()
        self.loading = False
        if self.player:
            try:
                self.player.stop()
            except RuntimeError:
                pass
        if self.recordings:
            self.recordings.stop_view()
        self.banner.place_forget()
        self.error.place_forget()
        self.home.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.home.lift()
        self.render()
        self.remember_view('home')

    def show_banner(self, seconds=4):
        self.banner.place(relx=0, rely=1, anchor='sw', relwidth=1, height=int(150*self.scale))
        self.banner.lift()
        if self.menu_open:
            self.menu.lift()
        self.message_until = time.monotonic()+seconds

    def render_recording_zap(self):
        for i,button in enumerate(self.recording_zap_buttons):
            button.configure(bg=AMBER if i==self.recording_zap_choice else TILE,
                             fg=BG if i==self.recording_zap_choice else WHITE)
        self.recording_zap_dialog.place(relx=.5,rely=.5,anchor='center')
        self.recording_zap_dialog.lift()

    def close_recording_zap(self):
        if hasattr(self,'recording_zap_dialog'):
            self.recording_zap_dialog.place_forget()
        self.recording_zap_target = None
        self.recording_zap_stopping = False

    def confirm_recording_zap(self, choice):
        if not choice:
            self.close_recording_zap()
            return
        if self.recording_zap_stopping:
            return
        self.recording_zap_stopping = True
        try:
            self.recordings.stop_for_zap()
        except ValueError:
            pass
        self.recording_zap_text.configure(text='Opname stoppen… Het opgenomen deel blijft bewaard.')
        self.finish_recording_zap()

    def finish_recording_zap(self):
        if not self.recording_zap_target:
            return
        if self.recordings.required_channel():
            self.root.after(100,self.finish_recording_zap)
            return
        target=self.recording_zap_target
        self.close_recording_zap()
        index=next((i for i,c in enumerate(self.channels) if c['id']==target),None)
        if index is not None:
            self.choose(index)

    def show_error(self, text):
        self.error.configure(text=text, wraplength=self.root.winfo_width()-100)
        self.error.place(relx=.5, rely=.5, anchor='center')
        self.error.lift()

    def remember_healthy_source(self, snapshot):
        position = snapshot.get('time-pos')
        now = time.monotonic()
        checked = snapshot.get('video-checked-at')
        healthy = (snapshot.get('video-black') is False
                   and isinstance(checked, (int, float)) and 0 <= now-checked <= 20
                   and isinstance(position, (int, float))
                   and snapshot.get('pause') is False
                   and snapshot.get('core-idle') is False
                   and snapshot.get('seeking') is False
                   and snapshot.get('paused-for-cache') is False
                   and (snapshot.get('aid') is None or snapshot.get('aid') is False or
                        (snapshot.get('current-ao') and snapshot.get('audio-out-params/samplerate'))))
        cache = snapshot.get('demuxer-cache-state') or {}
        healthy = healthy and cache.get('underrun') is not True
        monitor = getattr(self, 'buffer_health', None)
        previous = getattr(self, 'source_health', None)
        self.source_health = position if healthy else None
        if not healthy:
            self.source_healthy_since = None
        elif getattr(self, 'source_healthy_since', None) is None:
            self.source_healthy_since = now
        if (healthy and previous is not None and position > previous + 1
                and now-self.source_healthy_since >= 30
                and (monitor is None or monitor.can_remember(now))):
            channel = self.channels[self.selected]
            source_id = self.active_source_id
            if getattr(self, 'remembered_source', None) != (channel['id'], source_id):
                try:
                    self.store.remember_source(channel['id'], source_id)
                except sqlite3.Error:
                    logging.getLogger('mijntv.stream').info('stream_preference_deferred')
                    return
                # Keep the current screen's cached sources in the same order as the database.
                channel['sources'].sort(key=lambda source: (source.get('account', 'primary') != self.live_preference(), source['id'] != source_id))
                self.recovery_policy().healthy(channel['id'],source_id)
                self.remembered_source = (channel['id'], source_id)
                self.tried_sources = {source_id}
                self.recovery_attempts = []
                logging.getLogger('mijntv.stream').info('stream_preferred source_id=%s', source_id)

    def check_primary_return(self):
        manager = getattr(self, 'primary_return', None)
        if not manager: return
        if (not self.watching or self.playing_recording or getattr(self, 'playing_catchup', None)
                or getattr(self, 'playing_cast', False) or self.loading
                or (self.recovery_pending and self.recovery_pending[0] not in ('buffering','buffer_budget'))
                or self.pending_zap or not self.channels
                or (self.recordings and self.recordings.required_channel())):
            manager.cancel()
            return
        channel = self.channels[self.selected]
        from .account_health import usable
        sources = [s for s in channel.get('sources', []) if usable(self.store, s.get('account', 'primary'))]
        sources = self.recovery_policy().available(channel['id'], sources, time.monotonic())
        # Do not let a phone reserve primary between the final availability
        # check and taking the validated source into use.
        with manager.hub.lock:
            candidate = manager.poll(channel, sources, self.active_source_id, time.monotonic())
            if candidate:
                logging.getLogger('mijntv.stream').info('stream_primary_return source_id=%s', candidate['id'])
                monitor = getattr(self, 'buffer_health', None)
                if monitor is not None: monitor.new_session(time.monotonic())
                self.active_source_id = candidate['id']
                self.start_stream(channel)

    def reject_spoken_source(self):
        if (self.playing_recording or getattr(self, 'playing_cast', False)
                or getattr(self, 'playing_catchup', None)):
            self.show_error('Dit geluidsspoor bevat gesproken ondertiteling en wordt overgeslagen.')
            return
        if not self.channels: return
        source_id = self.active_source_id
        try:
            self.store.block_source(source_id)
        except sqlite3.Error:
            logging.getLogger('mijntv.stream').info('spoken_source_block_deferred source_id=%s', source_id)
        channel = self.channels[self.selected]
        channel['sources'] = [s for s in channel.get('sources', []) if s.get('id') != source_id]
        logging.getLogger('mijntv.stream').info('spoken_source_rejected source_id=%s', source_id)
        if self.recordings and isinstance(self.recordings.required_channel(), dict):
            self.loading = False
            self.recovery_pending = None
            self.show_error('Deze opnamebron gebruikt gesproken ondertiteling. Het geluid blijft uit; '
                            'stop de opname om een andere bron te kiezen.')
            return
        if not channel['sources']:
            self.loading = False
            self.recovery_pending = None
            if self.player: self.player.stop()
            if self.recordings: self.recordings.stop_view()
            self.show_error('Voor deze zender is nu geen bron zonder gesproken ondertiteling beschikbaar.')
            return
        self.recover_stream('spoken_subtitles')

    def recovery_policy(self):
        policy=getattr(self,'source_recovery',None)
        if policy is None:policy=self.source_recovery=SourceRecovery()
        policy.preferred=self.live_preference()
        return policy

    def defer_recovery(self,reason,snapshot,due):
        self.recovery_pending=(reason,snapshot)
        self.recovery_due=due

    def recover_stream(self, reason, snapshot=None):
        if not self.watching or self.playing_recording or not self.channels:
            return
        required = self.recordings.required_channel() if self.recordings else None
        if isinstance(required,dict):
            # A disconnected/slow viewer can rejoin the same pinned feed while
            # the recorder continues. A closed feed must wait for recorder recovery.
            self.loading = False
            self.recording_recovery_needed = True
            now = time.monotonic()
            if (required.get('stream_token') and
                    now-getattr(self, 'recording_view_retry_at', float('-inf')) >= 15):
                self.recording_view_retry_at = now
                logging.getLogger('mijntv.stream').info('recording_view_reconnect reason=%s', reason)
                self.start_stream(self.channels[self.selected])
                self.show_error('Kijkverbinding wordt hersteld. De opname blijft doorlopen.')
            else:
                self.show_error('Kijkverbinding onderbroken. De opname blijft actief; herstel wordt afgewacht.')
            return
        now=time.monotonic()
        channel=self.channels[self.selected];channel_id=channel.get('id');active_id=getattr(self,'active_source_id',None)
        policy=self.recovery_policy()
        sources=channel.get('sources') or [channel]
        active=next((s for s in sources if s.get('id')==active_id),{})
        from .provider_endpoints import endpoints
        endpoint_manager=endpoints(self.store)
        role=active.get('account','primary')
        from .account_health import usable
        if reason != 'spoken_subtitles' and usable(self.store,role) and endpoint_manager.retry_source(role,channel_id,active_id):
            self.loading=False
            self.recovery_pending=None
            if self.player:self.player.stop_and_wait()
            if self.recordings:self.recordings.stop_view()
            logging.getLogger('mijntv.stream').info('stream_fault reason=provider_dns_origin account=%s channel_id=%s snapshot=%s',role,channel_id,snapshot)
            logging.getLogger('mijntv.stream').info('stream_dns_origin_retry account=%s channel_id=%s',role,channel_id)
            self.show_error('DNS-storing. Alternatief serveradres voor hetzelfde account wordt gebruikt…')
            self.start_stream(channel)
            return
        failed_roles=set()
        if reason!='spoken_subtitles':
            if provider_dns_failed(getattr(self.store,'path',None)) or endpoint_manager.exhausted('primary'):failed_roles.add('primary')
            if provider_dns_route(getattr(self.store,'path',None),'backup')[0]=='exhausted' or endpoint_manager.exhausted('backup'):failed_roles.add('backup')
        provider_dns_outage=bool(failed_roles)
        dns_failure=active.get('account','primary') in failed_roles
        preferred=self.live_preference()
        fallback=fallback_account(preferred)
        if (not dns_failure and reason=='stalled' and buffered_audio_stall(snapshot,now)
                and policy.retry_player(channel_id,active_id,now)):
            # Audio/demuxing still advance and data is buffered: restart the
            # player once before attributing this to the provider/account.
            self.loading=False
            self.recovery_pending=None
            logging.getLogger('mijntv.stream').info(
                'stream_local_reopen reason=av_clock_stall channel_id=%s source_id=%s',channel_id,active_id)
            if self.player:
                self.player.close()
                self.player=None
            self.show_error('Videospeler wordt opnieuw gestart…')
            self.start_stream(channel)
            return
        if reason!='source_cooldown' and policy.failed(channel_id,active_id,getattr(self,'source_attempt_serial',0),now):
            if channel_id:
                try:self.store.forget_source(channel_id,active_id)
                except sqlite3.Error:log=logging.getLogger('mijntv.stream');log.info('stream_preference_deferred')
                self.remembered_source=None
            logging.getLogger('mijntv.stream').info('stream_source_cooldown channel_index=%s source_id=%s',self.selected,active_id)
        self.recovery_attempts=[stamp for stamp in self.recovery_attempts if now-stamp<600]
        interval=retry_interval(reason,snapshot)
        if not dns_failure and self.recovery_attempts and now-self.recovery_attempts[-1]<interval:
            self.defer_recovery(reason,snapshot,self.recovery_attempts[-1]+interval)
            return
        log=logging.getLogger('mijntv.stream')
        self.recovery_pending=None
        from .account_health import usable
        sources=[s for s in sources if usable(self.store,s.get('account','primary'))]
        if provider_dns_outage:
            sources=[s for s in sources if s.get('account', 'primary') not in failed_roles]
        ready=policy.available(channel_id,sources,now)
        if provider_dns_outage and not ready:
            self.defer_recovery(reason,snapshot,policy.next_available(channel_id,sources,now) if sources else now+30)
            self.show_error('DNS-storing bij een provider. Wachten op een ander beschikbaar account…')
            return
        if sources and not ready:
            self.defer_recovery('source_cooldown',snapshot,policy.next_available(channel_id,sources,now))
            self.show_error('De zenderbronnen krijgen even rust. Verbinding wordt automatisch opnieuw geprobeerd…')
            return
        tried=getattr(self,'tried_sources',set())
        untried=[s for s in ready if s.get('id') and s['id'] not in tried]
        candidates=untried or [s for s in ready if s.get('id')]
        alternative=(candidates[0] if candidates else None) if reason == 'spoken_subtitles' else next(
            (s for s in candidates if s.get('account','primary')!=active.get('account','primary')),
            candidates[0] if candidates else None)
        buffer_rescue = False
        if reason in ('buffering', 'buffer_budget'):
            role = active.get('account', 'primary')
            monitor = getattr(self, 'buffer_health', None)
            force_backup = dns_failure or reason == 'buffer_budget' or (monitor is not None and monitor.backup_due(now))
            primary = [s for s in untried if s.get('account', 'primary') == preferred]
            backups = [s for s in ready if s.get('account', 'primary') == fallback and s.get('id') != active_id]
            # Keep one shared minute, including startup of the trial source.
            # Reserve the final global recovery attempt for a backup account.
            alternative = (primary[0] if role == preferred and not force_backup and primary
                           and len(self.recovery_attempts) < 6 else backups[0] if backups else None)
            if alternative is None:
                self.defer_recovery('buffer_budget' if role == preferred else reason, snapshot, now+60)
                self.show_error('Buffertekort vastgesteld. Er is nu geen andere vrije bron beschikbaar.')
                return
        other_account=alternative and alternative.get('account','primary')!=active.get('account','primary')
        if reason in ('buffering', 'buffer_budget'):
            buffer_rescue = bool(other_account and active.get('account','primary') == preferred
                                 and not getattr(monitor, 'backup_attempted', False))
        buffer_rescue = buffer_rescue or bool(dns_failure and other_account)
        # A fresh second account may rescue an exhausted variant budget, but the
        # global eight-attempt limit still bounds repeated provider failures.
        if (len(self.recovery_attempts)>=8 and not buffer_rescue) or (len(self.recovery_attempts)>=max(3,min(8,len(sources))) and not other_account):
            due=max(now+60,self.recovery_attempts[0]+600) if self.recovery_attempts else now+60
            self.defer_recovery(reason,snapshot,due)
            self.show_error('De uitzending blijft onderbroken. Kies een andere zender of wacht op de volgende herstelpoging.')
            return
        log.info('%s reason=%s channel_index=%s snapshot=%s',
                 'stream_policy_rejected' if reason == 'spoken_subtitles' else 'stream_fault',reason,self.selected,snapshot)
        self.recovery_attempts.append(now)
        if dns_failure:
            log.info('stream_provider_dns_failover channel_index=%s recent_window_seconds=90', self.selected)
        if alternative:
            self.active_source_id = alternative['id']
            log.info('%s source_id=%s group=%s',
                     'stream_policy_fallback' if reason == 'spoken_subtitles' else 'stream_fallback',
                     alternative['id'], alternative.get('group_name', ''))
        log.info('stream_reopen attempt=%s', len(self.recovery_attempts))
        self.show_error('DNS-storing. Overschakelen naar het andere kijkaccount…' if dns_failure
                        else 'Uitzending onderbroken. Verbinding wordt hersteld…')
        if self.player:
            if reason in ('buffering','buffer_budget'):
                # Release the old connection, but keep a responsive renderer.
                self.player.stop_and_wait()
                if self.player.process.poll() is not None:
                    self.player = None
            else:
                self.player.close()
                self.player = None
        self.start_stream(self.channels[self.selected])

    def check_buffer_health(self, pinned=False):
        if (not self.watching or self.playing_recording or getattr(self, 'playing_catchup', None)
                or getattr(self, 'playing_cast', False) or not self.channels):
            return False
        channel = self.channels[self.selected]
        source = next((s for s in channel.get('sources', []) if s.get('id') == getattr(self, 'active_source_id', None)), None)
        if not source: return False
        monitor = getattr(self, 'buffer_health', None)
        now = time.monotonic()
        if not self.player or getattr(self, 'pending_zap', None):
            # MPV initialization must not silently restart the recovery minute.
            if (monitor is not None and monitor.key and monitor.key[0] == channel['id']
                    and monitor.backup_due(now) and not monitor.budget_reported
                    and source.get('account','primary') == self.live_preference() and not pinned):
                monitor.budget_reported = True
                self.recover_stream('buffer_budget')
                changed = self.active_source_id != source['id']
                if changed: monitor.backup_attempted = True
                return changed
            return False
        if monitor is None:
            monitor = self.buffer_health = BufferHealth()
        if getattr(monitor, 'pinned', False) and not pinned:
            monitor.reported = monitor.budget_reported = False
        monitor.pinned = pinned
        monitor.preferred = self.live_preference()
        snapshot = self.player.snapshot()
        action = monitor.observe(channel['id'], source, getattr(self, 'source_attempt_serial', 0), snapshot,
                                 now, loading=getattr(self, 'loading', False))
        if (snapshot.get('pause') is True and self.recovery_pending
                and self.recovery_pending[0] in ('buffering','buffer_budget')):
            self.recovery_pending = None
        if (getattr(monitor, 'improved', False) and self.recovery_pending
                and self.recovery_pending[0] in ('buffering','buffer_budget')):
            self.recovery_pending = None
            monitor.reported = monitor.budget_reported = False
        changed = False
        if action and not pinned and (not self.recovery_pending or action == 'backup'):
            context = monitor.key
            self.recover_stream('buffer_budget' if action == 'backup' else 'buffering', snapshot)
            changed = self.active_source_id != source['id']
            if changed:
                monitor.switched(context, now)
                if any(s.get('id') == self.active_source_id and s.get('account','primary') != self.live_preference() for s in channel.get('sources', [])):
                    monitor.backup_attempted = True
        from .reliability import account_key
        for report in monitor.drain():
            role = report.pop('account')
            channel_id = report.pop('channel_id')
            source_id = report.pop('source_id')
            logging.getLogger('mijntv.stream').info(
                'stream_buffer_health account=%s account_key=%s channel_id=%s source_id=%s metrics=%s',
                role, account_key(self.store, role), channel_id, source_id, report)
        return changed

    def poll_player(self):
        try:
            self._poll_player()
        finally:
            # A transient failure must never stop event handling or banner expiry.
            self.root.after(100, self.poll_player)

    def _poll_player(self):
        self.update_watch_clock()
        if self.watching and time.monotonic()>self.message_until:
            self.banner.place_forget()
        discover = getattr(self, 'discover', None)
        if discover and discover.playing:
            if self.player:
                while True:
                    try:
                        event = self.player.events.get_nowait()
                    except queue.Empty:
                        break
                    if not discover.player_event(event):
                        break
            return
        required=self.recordings.required_channel() if self.recordings else None
        if (isinstance(required,dict) and required.get('stream_token') and self.watching and
                not self.playing_recording and self.channels and
                self.channels[self.selected]['id']==required['id'] and
                getattr(self,'playing_stream_token',None)!=required['stream_token']):
            self.recording_recovery_needed=False
            self.start_stream(self.channels[self.selected])
            self.show_error('Opname hersteld. Het eerdere deel blijft bewaard.')
            self.root.after(5000,self.error.place_forget)
        if getattr(self,'recording_recovery_needed',False) and not isinstance(required,dict):
            self.recording_recovery_needed=False
            self.recover_stream('recording_source_ended',self.player.snapshot() if self.player else None)
        if (isinstance(required,dict) and self.watching and not self.playing_recording and
                self.channels and self.channels[self.selected]['id']!=required['id']):
            index=next((i for i,c in enumerate(self.channels) if c['id']==required['id']),None)
            if index is not None:
                self.choose(index)
                self.show_error('Geplande opname gestart. Kijken en opnemen delen nu deze zender.')
                self.root.after(5000,self.error.place_forget)
        if (getattr(self, 'playing_catchup', None) and self.watching and self.recordings.archive_stop is None and not self.pending_zap):
            self.open_panel('guide')
            self.show_error('Terugkijken gestopt: een geplande opname is gestart.')
            self.root.after(5000, self.error.place_forget)
        if (self.recovery_pending and self.recovery_pending[0] in ('buffering','buffer_budget')
                and self.player and self.player.snapshot().get('pause') is True):
            self.recovery_pending = None
        if self.recovery_pending and self.watching:
            due=getattr(self,'recovery_due',None)
            if due is None:
                due=max(self.recovery_attempts[-1] if self.recovery_attempts else 0,getattr(self,'recovery_checked_at',0))+60
            if time.monotonic()>=due:
                self.recovery_checked_at=time.monotonic()
                reason,snapshot=self.recovery_pending
                self.recovery_pending=None
                self.recover_stream(reason,snapshot)
        if self.check_buffer_health(pinned=isinstance(required, dict)):
            return
        if self.player:
            if (self.watching and not self.playing_recording and not getattr(self, 'playing_catchup', None)
                    and not getattr(self, 'playing_cast', False) and time.monotonic()-self.last_stream_sample >= 15):
                self.last_stream_sample = time.monotonic()
                snapshot = self.player.snapshot()
                channel = self.channels[self.selected]
                source = next((s for s in channel.get('sources', []) if s['id'] == self.active_source_id), {})
                account = source.get('account', 'primary')
                from .reliability import account_key
                logging.getLogger('mijntv.stream').info(
                    'stream_sample channel_index=%s account=%s account_key=%s channel_id=%s snapshot=%s',
                    self.selected, account, account_key(self.store, account), channel['id'], snapshot)
                self.remember_healthy_source(snapshot)
                self.check_primary_return()
            while True:
                try:
                    event = self.player.events.get_nowait()
                except queue.Empty:
                    break
                if not self.watching or self.pending_zap:
                    continue
                if event['event'] == 'diagnostic-error':
                    now = time.monotonic()
                    if now-self.last_diagnostic >= 5:
                        self.last_diagnostic = now
                        logging.getLogger('mijntv.stream').info('player_error category=%s', event['category'])
                elif event['event'] == 'spoken-subtitles':
                    if 'generation' in event and event['generation'] != self.player.generation:
                        continue
                    self.reject_spoken_source()
                    break
                elif event['event'] == 'stalled':
                    self.recover_stream(event.get('reason', 'stalled'), event['snapshot'])
                elif event['event']=='tracks-changed':
                    if event.get('generation')==self.player.generation:
                        self.apply_cast_subtitles()
                elif event['event']=='file-loaded':
                    self.recording_recovery_needed = False
                    self.recovery_pending = None
                    self.loading = False
                    self.root.focus_force()
                    self.error.place_forget()
                    if self.playing_cast:
                        self.restore_cast_playback()
                        self.apply_cast_subtitles()
                        self.banner_label.configure(text='YouTube cast · IPTV thuis')
                    elif getattr(self, 'playing_catchup', None):
                        self.banner_label.configure(text='Terugkijken · '+self.playing_catchup['title'])
                    elif self.playing_recording:
                        self.banner_label.configure(text='Opname afspelen — Terug: opnames')
                    elif self.channels:
                        self.banner_label.configure(text=f'{self.selected+1} · {self.channels[self.selected]["label"]}   —   Pijltjes: zappen')
                    self.show_banner()
                elif (event['event']=='end-file' and event.get('reason') in ('error','eof')) or event['event']=='disconnected':
                    self.loading = False
                    if self.playing_cast:
                        ended = event.get('reason') == 'eof'
                        self.go_home()
                        self.cast_ended = ended
                        if not ended:
                            self.show_error('Deze YouTube-video kon niet worden afgespeeld.')
                        continue
                    elif getattr(self, 'playing_catchup', None):
                        self.open_panel('guide')
                        if event.get('reason') == 'error':
                            self.show_error('Deze uitzending kon niet worden afgespeeld. Probeer een andere uitzending.')
                    elif self.playing_recording:
                        self.open_panel('recordings')
                        continue
                    self.recover_stream(event.get('reason') or 'disconnected', self.player.snapshot())
                    break
        if (self.watching and getattr(self,'loading',False) and not self.pending_zap
                and time.monotonic()-self.loading_started>50):
            self.loading = False
            if self.playing_recording:
                self.show_error('Verbinden duurt te lang. Kies een andere opname of druk op Terug.')
            else:
                self.recover_stream('loading_timeout', self.player.snapshot() if self.player else None)

    def update_epg_notice(self):
        now = time.time()
        if (not self.watching or self.playing_recording or self.menu_open or self.panel_mode
                or getattr(self, 'loading', False) or not self.channels):
            self.epg_notice.place_forget()
            self.epg_notice_key = None
            return
        channel = self.channels[self.selected]
        programme = (channel.get('epg') or {}).get('next') or {}
        start, title = programme.get('start'), programme.get('title')
        if not isinstance(start, (int, float)) or not isinstance(title, str) or not title.strip() or not 0 < start-now <= 600:
            self.epg_notice.place_forget()
            self.epg_notice_key = None
            return
        key = (channel['id'], start)
        if key == self.epg_notice_key:
            if time.monotonic() >= self.epg_notice_until:
                self.epg_notice.place_forget()
            return
        self.epg_notice.place_forget()
        self.epg_notice_key = None
        if key in self.epg_notice_seen:
            return
        self.epg_notice_seen.append(key)
        self.epg_notice_key = key
        self.epg_notice_until = time.monotonic()+12
        minutes = max(1, math.ceil((start-now)/60))
        clock = time.strftime('%H:%M', time.localtime(start))
        self.epg_notice_heading.configure(text=f'{channel["label"]}  ·  Over {minutes} min  ·  {clock}')
        self.epg_notice_title.configure(text=title[:180], wraplength=max(220, int(self.screen_width*.28)))
        self.epg_notice.place(relx=.98, rely=.035, anchor='ne')
        self.epg_notice.lift()

    def show_watch_clock(self):
        self.watch_clock_until=time.monotonic()+4
        self.update_watch_clock()

    def update_watch_clock(self):
        if not hasattr(self,'watch_clock'):
            return
        if (not self.watching or self.menu_open or self.panel_mode or
                getattr(self,'recording_zap_target',None) or
                time.monotonic()>=self.watch_clock_until):
            self.watch_clock.place_forget()
            return
        offset=self.epg_notice.winfo_height()+12 if self.epg_notice.winfo_ismapped() else 0
        self.watch_clock.configure(text=time.strftime('%H:%M'))
        self.watch_clock.place(relx=.98,rely=.035,y=offset,anchor='ne')
        self.watch_clock.lift()

    def tick(self):
        self.update_epg_notice()
        self.clock.configure(text=time.strftime('%H:%M'))
        self.root.after(1000, self.tick)

    def change_volume(self, delta=None):
        if delta is None:
            self.muted = not self.muted
        else:
            self.volume = max(0, min(100, self.volume + delta))
            self.muted = False
            self.store.set_setting('volume', str(self.volume))
        if self.player:
            try:
                self.player.command('set_property', 'volume', self.volume)
                self.player.command('set_property', 'mute', self.muted)
            except RuntimeError:
                pass
        self.volume_label.configure(text='Geluid uit' if self.muted else f'Volume {self.volume}%')
        self.volume_label.place(relx=.5, rely=.06, anchor='n')
        self.volume_label.lift()
        if self.volume_timer:
            self.root.after_cancel(self.volume_timer)
        self.volume_timer = self.root.after(2000, self.hide_volume)

    def hide_volume(self):
        self.volume_timer = None
        self.volume_label.place_forget()

    def reset_seek(self):
        if self.seek_release_timer is not None:
            self.root.after_cancel(self.seek_release_timer)
            self.seek_release_timer = None
        self.seek_key = None
        self.seek_step = 15

    def reset_inputs(self):
        self.reset_seek()
        for timer in self.action_releases.values():
            self.root.after_cancel(timer)
        self.action_releases.clear()
        self.action_keys.clear()

    def release_seek(self, event):
        if event.keysym in getattr(self, 'action_keys', set()):
            previous = self.action_releases.pop(event.keysym, None)
            if previous is not None:
                self.root.after_cancel(previous)
            def release():
                self.action_releases.pop(event.keysym, None)
                self.action_keys.discard(event.keysym)
            self.action_releases[event.keysym] = self.root.after(80, release)
        if event.keysym == self.seek_key:
            # X11 may emit release/press pairs during keyboard auto-repeat.
            if self.seek_release_timer is not None:
                self.root.after_cancel(self.seek_release_timer)
            self.seek_release_timer = self.root.after(80, self.reset_seek)

    def seek_recording(self, key):
        now = time.monotonic()
        if self.seek_release_timer is not None:
            self.root.after_cancel(self.seek_release_timer)
            self.seek_release_timer = None
        if self.seek_key != key:
            self.seek_started = now
            self.seek_last = float('-inf')
            self.seek_key = key
        held = now - self.seek_started
        self.seek_step = 30 if held >= 2 else 15
        # Limit commands from fast remote/keyboard repeat to two per second.
        if now - self.seek_last < .5:
            return
        try:
            self.player.command('seek', self.seek_step * (-1 if key == 'Left' else 1), 'relative')
            self.seek_last = now
            self.seek_visible_until = now + 3
        except RuntimeError as error:
            self.reset_seek()
            self.show_error(str(error))

    @staticmethod
    def recording_time(seconds):
        seconds = max(0, int(seconds))
        hours, remainder = divmod(seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        return f'{hours}:{minutes:02d}:{seconds:02d}' if hours else f'{minutes}:{seconds:02d}'

    def update_recording_progress(self):
        active = self.watching and self.playing_recording and self.player and not self.menu_open
        if active and time.monotonic() < self.seek_visible_until:
            status = self.player.snapshot()
            position, duration = status.get('time-pos'), status.get('duration')
            valid = lambda value: isinstance(value, (int, float)) and math.isfinite(value)
            position = max(0, position) if valid(position) else 0
            duration = duration if valid(duration) and duration > 0 else None
            if duration:
                position = min(position, duration)
            text = self.recording_time(position) + ' / ' + (self.recording_time(duration) if duration else '—')
            if self.seek_key:
                text += f"   {'◀◀' if self.seek_key == 'Left' else '▶▶'} {self.seek_step} sec per stap"
            elif status.get('pause') is True:
                text += '   Gepauzeerd'
            self.recording_position.configure(text=text)
            self.recording_progress.place(relx=.08, rely=.96, relwidth=.84, anchor='sw')
            self.recording_progress.lift()
            width = self.recording_bar.winfo_width()
            self.recording_bar.delete('all')
            if duration:
                self.recording_bar.create_rectangle(0, 0, width * position / duration, 12,
                                                    fill=AMBER, outline='')
        else:
            self.recording_progress.place_forget()
            if not active:
                self.reset_seek()
                self.seek_visible_until = 0
        self.root.after(250, self.update_recording_progress)

    def key(self, event):
        self.restore_pending = False
        key = event.keysym
        if hasattr(event, 'keycode') and key in ('Return', 'KP_Enter', 'space', 'r', 'R', 'XF86Record'):
            timer = self.action_releases.pop(key, None)
            if timer is not None:
                self.root.after_cancel(timer)
            if key in self.action_keys:
                return 'break'
            self.action_keys.add(key)
        if getattr(self, 'cast_pairing_visible', False) and key in ('Escape','BackSpace','XF86Back','XF86Stop'):
            self.close_cast_pairing()
            return 'break'
        discover = getattr(self, 'discover', None)
        if discover and not self.menu_open and not getattr(self, 'playing_cast', False) and (discover.visible or discover.playing):
            if key in ('XF86AudioRaiseVolume', 'XF86AudioLowerVolume', 'XF86AudioMute'):
                self.change_volume({'XF86AudioRaiseVolume':5, 'XF86AudioLowerVolume':-5}.get(key))
                return 'break'
            handled = discover.key(event)
            if handled:
                return handled
        if getattr(self, 'programme_actions', None):
            if key in ('Escape', 'BackSpace', 'XF86Back', 'XF86Stop', 'Left'):
                self.close_programme_actions()
            elif key in ('Up', 'Down'):
                self.programme_pointer_navigation = True
                self.programme_action_selected = max(0, min(len(self.programme_actions)-1,
                                                           self.programme_action_selected+(-1 if key == 'Up' else 1)))
                self.render_programme_actions()
            elif key in ('Return', 'KP_Enter', 'space'):
                self.confirm_programme_action()
            return 'break'
        if getattr(self,'recording_zap_target',None):
            if self.recording_zap_stopping:
                return 'break'
            if key in ('Escape','BackSpace','XF86Back'):
                self.close_recording_zap()
            elif key in ('Left','Right','Up','Down'):
                self.recording_zap_choice = 1-self.recording_zap_choice
                self.render_recording_zap()
            elif key in ('Return','KP_Enter','space'):
                self.confirm_recording_zap(self.recording_zap_choice)
            return 'break'
        if key in ('XF86AudioRaiseVolume', 'XF86AudioLowerVolume', 'XF86AudioMute'):
            self.change_volume({'XF86AudioRaiseVolume':5, 'XF86AudioLowerVolume':-5}.get(key))
            return 'break'
        if key in ('XF86Record', 'r', 'R'):
            if self.panel_mode == 'guide':
                self.toggle_guide_recording()
            elif self.panel_mode == 'recordings' and self.panel_items and self.panel_items[self.panel_selected]['state'] in ('queued', 'recording'):
                try:
                    self.recordings.cancel(self.panel_items[self.panel_selected]['id'])
                    self.panel_items = self.recording_items()
                    self.panel_selected = min(self.panel_selected, max(0, len(self.panel_items)-1))
                    self.render_panel()
                except (ValueError, OSError) as error:
                    self.show_error(str(error) if isinstance(error, ValueError) else 'Opname niet bereikbaar.')
            else:
                self.record_current()
            return 'break'
        if key in ('Menu', 'XF86MenuKB', 'F2', 'o', 'O'):
            self.toggle_menu()
            return 'break'
        if getattr(self, 'menu_open', False):
            if key in ('Escape', 'BackSpace', 'XF86Back', 'XF86Stop', 'Left', 'Right'):
                self.close_menu()
            elif key in ('Up', 'Down'):
                self.menu_selected = max(0, min(len(self.menu_buttons)-1, self.menu_selected + (-1 if key == 'Up' else 1)))
                self.render_menu()
            elif key in ('Return', 'KP_Enter', 'space'):
                self.menu_choose()
            return 'break'
        if key == 'Down' and getattr(self, 'playing_cast', False):
            self.programme_pointer_navigation = True
            self.cast_playback_menu()
            return 'break'
        if key in ('Escape','BackSpace','XF86Back','XF86Stop') and getattr(self, 'playing_cast', False):
            self.go_home()
            return 'break'
        if key in ('Escape','BackSpace','XF86Back','XF86Stop') and getattr(self, 'playing_catchup', None):
            self.open_panel('guide')
            return 'break'
        if key in ('Escape','BackSpace','XF86Back','XF86Stop') and getattr(self, 'playing_recording', None):
            self.open_panel('recordings')
            return 'break'
        if key in ('Escape','BackSpace','XF86Back','XF86Stop'):
            self.go_home()
        elif getattr(self, 'panel_mode', None):
            if key in ('Return', 'KP_Enter', 'space'):
                self.panel_choose()
            elif self.panel_mode == 'recordings' and key in ('Left', 'Right'):
                self.select_recording_tab('planned' if key == 'Left' else 'saved')
            elif key in ('Up', 'Down', 'Prior', 'Next'):
                delta = {'Up':-1, 'Down':1, 'Prior':-6, 'Next':6}[key]
                if self.panel_mode == 'guide':
                    self.guide_view.move(delta)
                else:
                    self.panel_selected = max(0, min(len(self.panel_items)-1, self.panel_selected+delta))
                    self.render_panel()
        elif self.watching:
            if getattr(self, 'playing_recording', None):
                if key in ('Left', 'Right') and self.player:
                    self.seek_recording(key)
                elif key in ('Return', 'KP_Enter', 'space') and self.player:
                    self.player.command('cycle', 'pause')
                    self.show_watch_clock()
                return 'break'
            if key in ('Right','Up','Prior','XF86AudioPrev'):
                self.zap(1)
            elif key in ('Left','Down','Next','XF86AudioNext'):
                self.zap(-1)
            elif key in ('Return','KP_Enter','space'):
                self.show_banner()
                self.show_watch_clock()
        elif self.channels:
            if key == 'Left' and self.selected % 5 == 0:
                self.toggle_menu()
                return 'break'
            if key in ('Return','KP_Enter','space'):
                self.choose(self.selected)
            elif key in ('Next','Prior'):
                self.change_page(1 if key=='Next' else -1)
            elif key in ('Left','Right','Up','Down'):
                delta = {'Left':-1,'Right':1,'Up':-5,'Down':5}[key]
                self.selected = max(0,min(len(self.channels)-1,self.selected+delta))
                self.page = self.selected//10
                self.render()
        return 'break' if key in ('Left','Right','Up','Down','Next','Prior','Return','KP_Enter','space','Escape','BackSpace') else None

    def toggle_fullscreen(self, event=None):
        self.root.attributes('-fullscreen', not self.root.attributes('-fullscreen'))
        return 'break'

    def close_workers(self):
        if getattr(self,'workers_closed',False):
            return
        self.workers_closed=True
        if getattr(self,'discover',None):self.discover.close()
        if getattr(self,'logo_stop',None):self.logo_stop.set()
        self.logo_requests.put(None)
        if getattr(self,'logo_thread',None):self.logo_thread.join(timeout=10)
        self.logo_images.clear()

    def run(self):
        try:
            self.root.mainloop()
        finally:
            if getattr(self, 'primary_return', None): self.primary_return.close()
            self.close_workers()
            self.casting.close()
            if self.player:
                self.player.close()
