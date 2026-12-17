"""Persistent TV quality totals, incrementally imported from private diagnostics."""
import ast
from contextlib import contextmanager
from collections import defaultdict
from datetime import datetime, timedelta
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import threading
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

FIELDS = ('watch_seconds', 'buffer_seconds', 'black_seconds', 'faults', 'switches', 'startup_seconds', 'starts')
VALUES = re.compile(r'\b(account|account_key|channel_id|source_id)=([^\s]+)')


def account_key(store, role):
    setting = 'backup_source' if role == 'backup' else 'source'
    q = parse_qs(urlsplit(store.setting(setting)).query)
    if q.get('username') and q.get('password'):
        return hashlib.sha256((q['username'][0]+'\0'+q['password'][0]).encode()).hexdigest()
    return role


class Reliability:
    def __init__(self, store, start=True):
        self.store = store
        self.directory = Path(store.path).parent
        self.path = self.directory/'account-quality.sqlite'
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.error = False
        self.thread = None
        with self.connect() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS totals (
                day TEXT, account TEXT, channel TEXT,
                watch_seconds REAL DEFAULT 0, buffer_seconds REAL DEFAULT 0, black_seconds REAL DEFAULT 0,
                faults INTEGER DEFAULT 0, switches INTEGER DEFAULT 0, startup_seconds REAL DEFAULT 0, starts INTEGER DEFAULT 0,
                PRIMARY KEY(day,account,channel));
                CREATE TABLE IF NOT EXISTS source_totals (
                    day TEXT, account TEXT, channel TEXT, source TEXT,
                    watch_seconds REAL DEFAULT 0, buffer_seconds REAL DEFAULT 0,
                    underruns INTEGER DEFAULT 0, switches INTEGER DEFAULT 0,
                    PRIMARY KEY(day,account,channel,source));
                CREATE TABLE IF NOT EXISTS cursors (file TEXT PRIMARY KEY, offset INTEGER);
                CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT);''')
        if start:
            self.thread = threading.Thread(target=self.run, name='account-quality', daemon=True)
            self.thread.start()

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        try:
            with db: yield db
        finally:
            db.close()

    def run(self):
        while not self.stop.is_set():
            try:
                self.scan();self.error = False
            except (OSError, sqlite3.Error, ValueError):
                self.error = True
            self.stop.wait(60)

    def scan(self):
        with self.lock, self.connect() as db:
            row = db.execute("SELECT value FROM state WHERE key='playback'").fetchone()
            state = json.loads(row[0]) if row else {}
            roles = {role: account_key(self.store, role) for role in ('primary', 'backup')}
            paths = sorted(self.directory.glob('stream-diagnostics.log.????-??-??'))
            paths.append(self.directory/'stream-diagnostics.log')
            for path in paths:
                if self.stop.is_set(): break
                try:
                    with path.open('rb') as file:
                        stat = path.stat();identity = str(stat.st_dev)+':'+str(stat.st_ino)
                        row = db.execute('SELECT offset FROM cursors WHERE file=?', (identity,)).fetchone()
                        offset = row[0] if row and row[0] <= stat.st_size else 0
                        file.seek(offset)
                        totals = defaultdict(lambda: [0]*len(FIELDS))
                        source_totals = defaultdict(lambda: [0]*4)
                        while not self.stop.is_set():
                            line = file.readline()
                            if not line: break
                            if not line.endswith(b'\n'):
                                file.seek(-len(line), 1);break
                            decoded = line.decode('utf-8', errors='replace')
                            self.parse(decoded, state, roles, totals)
                            self.parse_buffer(decoded, roles, source_totals)
                        offset = file.tell()
                        for (day, account, channel), values in totals.items():
                            db.execute('INSERT INTO totals VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(day,account,channel) DO UPDATE SET '+
                                ','.join(f'{name}={name}+excluded.{name}' for name in FIELDS),
                                (day,account,channel,*values))
                        for (day, account, channel, source), values in source_totals.items():
                            db.execute('INSERT INTO source_totals VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(day,account,channel,source) DO UPDATE SET '
                                       'watch_seconds=watch_seconds+excluded.watch_seconds, buffer_seconds=buffer_seconds+excluded.buffer_seconds, '
                                       'underruns=underruns+excluded.underruns, switches=switches+excluded.switches',
                                       (day,account,channel,source,*values))
                        db.execute('INSERT OR REPLACE INTO cursors VALUES (?,?)', (identity,offset))
                except FileNotFoundError:
                    continue
            db.execute("INSERT OR REPLACE INTO state VALUES ('playback',?)", (json.dumps(state),))
            db.execute("INSERT OR REPLACE INTO state VALUES ('updated',?)", (datetime.now(ZoneInfo('Europe/Amsterdam')).isoformat(),))

    @staticmethod
    def parse(line, state, roles, totals):
        if len(line) < 30 or 'diagnostic_probe=True' in line: return
        event = line[24:].removeprefix('INFO ').strip()
        if not event.startswith(('stream_sample ', 'stream_fault ', 'stream_fallback ', 'stream_preferred ',
                                 'stream_start ', 'stream_first_data ', 'stream_primary_return ')):
            return
        try:
            timestamp = datetime.strptime(line[:23], '%Y-%m-%d %H:%M:%S,%f').replace(tzinfo=ZoneInfo('Europe/Amsterdam')).timestamp()
        except ValueError: return
        values = dict(VALUES.findall(event))
        role = values.get('account')
        if role and role not in ('primary','backup'): return
        source = values.get('source_id')
        if role is None and source:
            role = 'backup' if source.startswith('backup:') else 'primary'
        key = values.get('account_key') or (roles.get(role) if role else state.get('account'))
        channel = values.get('channel_id') or state.get('channel', '')
        day = line[:10]
        if event.startswith('stream_start '):
            state['start'] = timestamp
        if event.startswith(('stream_fallback ', 'stream_primary_return ')) and key and key != state.get('account'):
            if event.startswith('stream_fallback ') and state.get('account'):
                totals[(day,state['account'],channel)][4] += 1
            state['previous'] = None
        if key and event.startswith(('stream_first_data ', 'stream_preferred ', 'stream_fallback ', 'stream_primary_return ', 'stream_sample ')):
            state.update(account=key,channel=channel)
        if event.startswith('stream_first_data '):
            started = state.pop('start', None)
            if key and started is not None and 0 <= timestamp-started <= 60:
                row = totals[(day,key,channel)];row[5] += timestamp-started;row[6] += 1
        elif event.startswith('stream_fault ') and key:
            totals[(day,key,channel)][3] += 1
        elif event.startswith('stream_sample ') and key:
            try: snapshot = ast.literal_eval(event.split('snapshot=',1)[1])
            except (ValueError,SyntaxError,IndexError): return
            if not isinstance(snapshot,dict): return
            previous = state.get('previous')
            if previous and previous[1:3] == [key,channel]:
                elapsed = timestamp-previous[0]
                if 0 < elapsed <= 30:
                    row = totals[(day,key,channel)];row[0] += elapsed
                    if previous[3]:row[1] += elapsed
                    if previous[4]:row[2] += elapsed
            state['previous'] = [timestamp,key,channel,snapshot.get('paused-for-cache') is True,snapshot.get('video-black') is True]

    @staticmethod
    def parse_buffer(line, roles, totals):
        if ' INFO stream_buffer_health ' not in line: return
        try:
            datetime.strptime(line[:23], '%Y-%m-%d %H:%M:%S,%f')
            values = dict(VALUES.findall(line))
            if values.get('account') not in ('primary','backup'): return
            if not values.get('source_id') or not values.get('channel_id'): return
            data = ast.literal_eval(line.split('metrics=',1)[1])
            numbers = [data[k] for k in ('watch_seconds','buffer_seconds','underruns','switches')]
            if not all(type(v) in (int,float) and math.isfinite(v) and v >= 0 for v in numbers): return
            if not 0 <= numbers[1] <= numbers[0] <= 30 or numbers[2] > 100 or numbers[3] > 1: return
            key = values.get('account_key') or roles[values['account']]
            row = totals[(line[:10],key,values['channel_id'],values['source_id'])]
            for i,value in enumerate(numbers): row[i] += value
        except (ValueError,SyntaxError,KeyError,IndexError,TypeError):
            return

    def source_status(self, since, roles):
        with self.connect() as db:
            rows = db.execute('SELECT account,channel,source,SUM(watch_seconds),SUM(buffer_seconds),SUM(underruns),SUM(switches) '
                              'FROM source_totals WHERE day>=? GROUP BY account,channel,source ORDER BY SUM(watch_seconds) DESC LIMIT 200', (since,)).fetchall()
        result = []
        with self.store.connect() as db:
            names = dict(db.execute('SELECT id,label FROM favorites'))
            for account,channel,source,watch,buffer,events,switches in rows:
                table = 'backup_channels' if source.startswith('backup:') else 'channels'
                meta = db.execute('SELECT name,group_name FROM '+table+' WHERE id IN (?,?) LIMIT 1',
                                  (source,source.removeprefix('backup:'))).fetchone()
                result.append({'account':roles.get(account,'previous'), 'channel':names.get(channel,'Eerdere zender'),
                               'source':meta[0] if meta else 'Eerdere bron', 'group':meta[1] if meta else '',
                               'watch_seconds':watch, 'buffer_seconds':buffer, 'underruns':events, 'switches':switches,
                               'buffer_percent':round(buffer*100/watch,2) if watch else None})
        return result

    def status(self, days=14):
        days = max(1,min(90,int(days)))
        since = (datetime.now(ZoneInfo('Europe/Amsterdam')).date()-timedelta(days=days-1)).isoformat()
        roles = {account_key(self.store,r):r for r in ('primary','backup')}
        with self.connect() as db:
            rows = db.execute('SELECT account,'+','.join('SUM('+name+')' for name in FIELDS)+
                              ' FROM totals WHERE day>=? GROUP BY account', (since,)).fetchall()
            updated = db.execute("SELECT value FROM state WHERE key='updated'").fetchone()
            first = db.execute('SELECT MIN(day) FROM totals').fetchone()[0]
        result = []
        for row in rows:
            item = dict(zip(FIELDS,row[1:]));item['account'] = roles.get(row[0],'previous')
            item['identity'] = row[0][:10]
            setting = 'backup_source' if item['account'] == 'backup' else 'source'
            item['server'] = urlsplit(self.store.setting(setting)).hostname if item['account'] != 'previous' else ''
            item['hours'] = round(item['watch_seconds']/3600,2)
            item['faults_per_hour'] = round(item['faults']*3600/item['watch_seconds'],2) if item['watch_seconds'] else None
            item['buffer_percent'] = round(item['buffer_seconds']*100/item['watch_seconds'],2) if item['watch_seconds'] else None
            item['average_startup_seconds'] = round(item['startup_seconds']/item['starts'],1) if item['starts'] else None
            result.append(item)
        return {'days':days,'since':since,'first_day':first,'updated':updated[0] if updated else None,
                'accounts':result,'sources':self.source_status(since, roles),'import_error':self.error,'scope':'tv_live',
                'note':'Herstelacties tellen geregistreerde herstelpogingen; één langere storing kan meerdere acties veroorzaken. Buffer- en zwartbeeldduur zijn benaderingen op basis van metingen per 15 seconden. Historische logs zijn gekoppeld aan de huidige accountgegevens. Nieuwe metingen volgen het account ook na omwisselen. Vergelijk voldoende kijktijd en vergelijkbare zenders; er worden geen extra streams voor deze statistieken gestart.'}

    def close(self):
        self.stop.set()
