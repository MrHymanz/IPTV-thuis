"""Bounded YouTube caption choices, without exposing subtitle URLs."""
import re

# Request ordinary CC and auto captions, but not every translated language or
# the live-chat replay. mpv's -J extractor call only retrieves their metadata.
EXTRACTOR_OPTIONS = {'write-subs':'', 'write-auto-subs':'',
                     'sub-langs':'nl.*,en.*,.*-orig,-live_chat'}


def subtitle_tracks(values):
    if not isinstance(values,list):return []
    result=[]
    for track in values:
        if not isinstance(track,dict) or track.get('type')!='sub':continue
        key=track.get('id')
        if type(key) is not int or key<1:continue
        language=track.get('lang','')
        if not isinstance(language,str) or not re.fullmatch(r'[A-Za-z0-9-]{0,35}',language):language=''
        title=track.get('title','')
        if not isinstance(title,str) or re.search(r'https?://|[/\\]|[\x00-\x1f]',title):title=''
        result.append({'id':key,'type':'sub','lang':language.lower(),'title':title[:80],
                       'selected':track.get('selected') is True,'default':track.get('default') is True})
        if len(result)>=64:break
    return result


def preferred_track(tracks):
    tracks=subtitle_tracks(tracks)
    def rank(track):
        language=track['lang'].split('-')[0]
        preference=0 if language in ('nl','nld','dut') else 1 if language in ('en','eng') else 2
        automatic=bool(re.search(r'auto|generated|gegenereerd',track['title'],re.I)) or track['lang'].endswith('-orig')
        return preference,automatic,not track['default'],track['id']
    return min(tracks,key=rank) if tracks else None


def language_label(track):
    language=track['lang'].split('-')[0]
    return {'nl':'Nederlands','nld':'Nederlands','dut':'Nederlands',
            'en':'Engels','eng':'Engels'}.get(language,track['lang'] or 'Beschikbare ondertitels')
