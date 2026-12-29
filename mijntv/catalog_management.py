"""VOD source inspection, low-priority reachability probes and series metadata audits."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import hashlib
import json
import queue
import threading
import time


class CatalogManagement:
    def __init__(self, vod, streams, artwork):
        self.vod,self.store,self.streams,self.artwork=vod,vod.store,streams,artwork
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='vod-check')
        self.lock=threading.Lock();self.job={'state':'idle'}
        with self.store.connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS series_audits (
                cache_key TEXT PRIMARY KEY,updated REAL NOT NULL,data TEXT NOT NULL)''')

    def close(self):self.pool.shutdown(wait=False,cancel_futures=True)

    def sources(self, kind, key):
        if kind not in ('movie','series'):raise ValueError('Kies een film of serie.')
        variants=self.vod.variants(kind,key);signature=self.vod.configuration_for(key)[2]
        items=[]
        with self.store.connect() as db:
            for item in variants:
                raw=self.vod.native_key(item['id'])
                where,args='v.signature=? AND v.kind=? AND v.id=?',[signature,kind,raw]
                if kind=='series':where,args="v.signature=? AND v.kind='episode' AND v.category=?",[signature,raw]
                row=db.execute('''SELECT max(o.last_success) AS last_success,max(o.last_failure) AS last_failure,
                    sum(o.failures) AS failures,max(h.failed_until) AS failed_until,sum(h.successes) AS successes
                    FROM vod_items v LEFT JOIN vod_source_observations o USING(signature,kind,id)
                    LEFT JOIN vod_source_health h USING(signature,kind,id) WHERE '''+where,args).fetchone()
                probe=db.execute('SELECT last_probe,probe_status FROM vod_source_observations WHERE signature=? AND kind=? AND id=?',(signature,kind,raw)).fetchone()
                blocked=self.vod.source_blocked(kind,item['id'])
                values={k:row[k] or 0 for k in row.keys()}
                state='Uitgesloten' if blocked else 'Tijdelijk vermeden' if values['failed_until']>time.time() else 'Afgespeeld' if values['last_success'] or values['successes'] else 'Nog niet bevestigd'
                items.append(dict(id=item['id'],kind=kind,title=item['title'],source_name=item['source_name'],blocked=blocked,state=state,**values,
                                  last_probe=probe['last_probe'] if probe else 0,probe_status=probe['probe_status'] if probe else ''))
        return {'signature':signature[:16],'items':items,'job':self.job,'notice':'Afgespeeld betekent een waargenomen start. Een bereikbaarheidstest leest kort data en bevestigt geen volledige aflevering. Uitsluiten geldt bij de volgende bronkeuze.'}

    def probe(self, kind, key):
        if kind not in ('movie','series'):raise ValueError('Kies een film of serie.')
        config=self.vod.configuration_for(key);self.vod._item(config,kind,str(key))
        role='backup' if str(key).startswith('backup:') else 'primary'
        with self.lock:
            if self.job.get('state')=='working':raise ValueError('Er loopt al een brontest.')
            with self.streams.lock:
                if self.streams.account_key(role) in self.streams.occupied_accounts():
                    raise ValueError('Het account is in gebruik. De test wacht niet en onderbreekt niemand.')
            self.job={'state':'working','id':str(key),'message':'Bereikbaarheid testen…'}
            self.pool.submit(self._probe,kind,str(key),config)
        return self.job

    def _probe(self, kind, key, configuration):
        feed=None;consumer=None
        role='backup' if str(key).startswith('backup:') else 'primary'
        try:
            self.vod.check(configuration)
            target_kind,target=kind,key
            sample=''
            if kind=='series':
                detail=self.vod._detail(kind,key)
                episodes=sorted(detail.get('episodes',[]),key=lambda e:(e['season']<=0 or e['number']<=0,e['season'],e['number']))
                if not episodes:raise ValueError('Deze versie bevat geen afleveringen om te testen.')
                target_kind,target='episode',episodes[0]['id']
                sample=' · steekproef S'+str(episodes[0]['season'])+'E'+str(episodes[0]['number'])
            playback=self.vod._playback(target_kind,target,configuration[2][:16])
            with self.streams.lock:
                if self.streams.account_key(role) in self.streams.occupied_accounts() or 'primary-check' in self.streams.slots:
                    raise ValueError('Account inmiddels in gebruik; test overgeslagen.')
                feed=self.streams.acquire('primary-check',{'id':'vod-check-'+target,'label':'VOD-brontest'},
                    {'id':target,'url':playback['url'],'account':role,'diagnostic_probe':True})
                consumer=feed.subscribe()
            try:chunk=consumer.get(timeout=8)
            except queue.Empty:chunk=None
            # A viewer can preempt this probe at any time. No extra decoder or
            # second provider connection runs outside the shared account lock.
            result=('Bron bereikbaar; data ontvangen' if chunk else 'Geen data ontvangen; test kan ook zijn onderbroken')+sample
            self.vod.check(configuration)
            with self.store.connect() as db:
                db.execute('INSERT OR IGNORE INTO vod_source_observations(signature,kind,id) VALUES (?,?,?)',(configuration[2],kind,self.vod.native_key(key)))
                db.execute('UPDATE vod_source_observations SET last_probe=?,probe_status=? WHERE signature=? AND kind=? AND id=?',(time.time(),result,configuration[2],kind,self.vod.native_key(key)))
            self.job={'state':'done','message':result}
        except Exception as error:
            self.job={'state':'error','message':str(error) if isinstance(error,ValueError) else 'De brontest is mislukt.'}
        finally:
            if feed:
                if consumer:feed.unsubscribe(consumer)
                with self.streams.lock:
                    if self.streams.slots.get('primary-check') is feed:
                        self.streams.slots.pop('primary-check',None);self.streams.feeds.pop(feed.token,None)

    def series_status(self, key, refresh=False, compare=True):
        config=self.vod.configuration_for(key);self.vod._item(config,'series',str(key))
        if refresh:
            ids=[self.vod.native_key(v['id']) for v in self.vod.variants('series',key)]
            with self.store.connect() as db:
                db.executemany("UPDATE vod_details SET updated=0 WHERE signature=? AND kind='series' AND id=?",((config[2],i) for i in ids))
        detail=self.vod.detail('series',key)
        ids=[self.vod.native_key(v['id']) for v in self.vod.variants('series',key)]
        with self.store.connect() as db:
            updates=[r[0] for i in ids for r in db.execute("SELECT updated FROM vod_details WHERE signature=? AND kind='series' AND id=?",(config[2],i))]
        result={'signature':config[2][:16],'updated':max(updates,default=0),'versions':len(ids),'specials':sum(e['season']==0 for e in detail['episodes']),
                'seasons':[], 'notice':detail.get('notice',''),'comparison':'Niet vergeleken: TMDB is niet ingesteld.'}
        counts={}
        for ep in detail['episodes']:
            if ep['season']>0:counts.setdefault(ep['season'],set()).add(ep['number'])
        expected={};key_value=self.store.setting('tmdb_key');tmdb=str(detail.get('tmdb_id') or '')
        if key_value and not (tmdb.isdigit() and int(tmdb)>0):result['comparison']='Geen betrouwbare TMDB-koppeling voor deze serie.'
        if not compare:result['comparison']='Vergelijk desgewenst met TMDB om ontbrekende afleveringen te controleren.'
        if compare and key_value and tmdb.isdigit() and int(tmdb)>0:
            cache=hashlib.sha256((config[2]+':'+str(key)+':'+tmdb+':'+key_value).encode()).hexdigest()
            with self.store.connect() as db:row=db.execute('SELECT updated,data FROM series_audits WHERE cache_key=?',(cache,)).fetchone()
            try:
                if row and time.time()-row['updated']<86400 and not refresh:expected=json.loads(row['data'])
                else:
                    info=self.artwork.request('tv/'+tmdb,key_value,language='nl-NL')
                    today=date.today().isoformat()
                    for season in info.get('seasons',[]):
                        n=season.get('season_number');aired=season.get('air_date') or ''
                        if isinstance(n,int) and n>0 and aired and aired<=today:
                            # Season totals can contain future episodes. Only call
                            # missing a count confirmed for an already aired season.
                            last=info.get('last_episode_to_air') or {}
                            last_season=last.get('season_number')
                            if not isinstance(last_season,int) or n>last_season:continue
                            count=last.get('episode_number') if n==last_season else season.get('episode_count')
                            expected[str(n)]=max(0,min(1000,int(count or 0)))
                    with self.store.connect() as db:db.execute('INSERT OR REPLACE INTO series_audits VALUES (?,?,?)',(cache,time.time(),json.dumps(expected)))
                result['comparison']='TMDB-vergelijking voor reeds uitgezonden seizoenen. Ontbrekend betekent niet dat de provider deze afleveringen kan leveren.'
            except (ValueError,TypeError,KeyError,AttributeError):result['comparison']='TMDB kon nu niet worden geraadpleegd; het provideraanbod blijft beschikbaar.'
        for n in sorted(set(counts)|{int(k) for k in expected}):
            have=len(counts.get(n,set()));total=expected.get(str(n))
            result['seasons'].append({'season':n,'available':have,'expected':total,'missing':sum(i not in counts.get(n,set()) for i in range(1,total+1)) if total is not None else None})
        self.vod.check(config)
        return result
