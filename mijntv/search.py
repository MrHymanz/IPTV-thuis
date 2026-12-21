"""One bounded search over permitted cached catalogues; never fetch provider lists."""
import time
from .discovery import normalized


class UnifiedSearch:
    def __init__(self, store, vod, recordings):
        self.store, self.vod, self.recordings = store, vod, recordings

    def search(self, query):
        if not isinstance(query,str) or len(query)>120:raise ValueError('Gebruik maximaal 120 tekens.')
        terms=normalized(query).split()[:12]
        if len(normalized(query))<2:raise ValueError('Typ minimaal twee tekens.')
        def matches(text):return all(t in normalized(text) for t in terms)
        groups={k:[] for k in ('live','guide','archive','movie','series','recording')}
        now=time.time()
        with self.store.connect() as db:
            favorites=[dict(r) for r in db.execute('''SELECT f.id,f.label,coalesce(e.epg_id,'') AS epg_id
                FROM favorites f LEFT JOIN favorite_epg e ON e.id=f.id ORDER BY f.position''')]
            for f in favorites:
                if matches(f['label']):groups['live'].append(dict(kind='live',id=f['id'],title=f['label']))
            db.create_function('search_match',1,lambda text:int(matches(text or '')))
            ids={f['id']:f['label'] for f in favorites}
            for f in favorites:
                if not f['epg_id']:continue
                for row in db.execute('''SELECT start,end,title FROM epg_programmes
                    WHERE epg_id=? AND end>? AND start<? AND search_match(title) ORDER BY start LIMIT 5''',
                    (f['epg_id'],now,now+7*86400)):
                    groups['guide'].append(dict(row,kind='guide',channel_id=f['id'],channel=f['label']))
            try:
                configuration=self.vod.configuration();signature=configuration[2]
                for kind in ('movie','series'):
                    selected=self.vod.selection(kind)
                    where,args='signature=? AND kind=?',[signature,kind]
                    if selected is not None:
                        where+=' AND category IN ('+','.join('?' for _ in selected)+')' if selected else ' AND 0'
                        args.extend(selected)
                    self.vod.discovery.ensure(db,signature,kind,where,args)
                    rows,_,_=self.vod.discovery.query(db,where,args,query,'title',0,12,kind=kind)
                    groups[kind]=[dict(self.vod.public(r,bool(self.store.setting('tmdb_key'))),display_title=r['display_title'],signature=signature[:16]) for r in rows]
                rows=db.execute('''SELECT p.channel_id,p.start,p.end,p.title,s.days FROM catchup_programmes p
                    JOIN catchup_sources s ON s.signature=p.signature AND s.stream_id=p.stream_id
                    WHERE p.signature=? AND p.end<=? AND p.start>=?-s.days*86400 AND s.days>0
                    AND search_match(p.title) ORDER BY p.start DESC LIMIT 100''',(signature,now,now)).fetchall()
                for r in rows:
                    if r['channel_id'] in ids:
                        groups['archive'].append(dict(kind='archive',id=r['channel_id'],channel_id=r['channel_id'],channel=ids[r['channel_id']],title=r['title'],start=r['start'],end=r['end'],archive=True))
            except ValueError:
                pass  # Live TV/recordings remain searchable without a VOD login.
        for item in self.recordings.list():
            if item.get('playable') and item['state'] not in ('queued','recording','cancelled') and matches(item['title']+' '+item.get('channel','')):
                groups['recording'].append({k:item[k] for k in ('id','title','channel','start','end')} | {'kind':'recording'})
        groups={k:v[:12] for k,v in groups.items()}
        return {'query':query,'groups':groups,'total':sum(map(len,groups.values())),
                'notice':'Zoekt in het lokaal opgehaalde aanbod en de beschikbare programmagids; maximaal 12 resultaten per onderdeel.'}
