"""Bounded, per-source cooldowns shared by zapping and automatic TV recovery."""
from collections import OrderedDict
import math


class SourceRecovery:
    def __init__(self):
        self.preferred='primary'
        self.failures=OrderedDict()
        self.last_failed_attempt=None
        self.player_retries=OrderedDict()

    def retry_player(self, channel, source, now):
        key=(channel,source)
        if now-self.player_retries.get(key,float('-inf'))<600:
            return False
        self.player_retries[key]=now
        self.player_retries.move_to_end(key)
        while len(self.player_retries)>512:self.player_retries.popitem(last=False)
        return True

    def failed(self, channel, source, attempt, now):
        if not source:return False
        marker=(channel,source,attempt)
        if marker==self.last_failed_attempt:return False
        self.last_failed_attempt=marker
        key=(channel,source);previous=self.failures.get(key)
        count=previous[1]+1 if previous and now<previous[0]+1800 else 1
        self.failures[key]=(now+min(120*2**min(count-1,3),900),count)
        self.failures.move_to_end(key)
        while len(self.failures)>512:self.failures.popitem(last=False)
        return True

    def healthy(self, channel, source):
        self.failures.pop((channel,source),None)

    def available(self, channel, sources, now):
        result=[s for s in sources if self.failures.get((channel,s.get('id')),(0,0))[0]<=now]
        # Equal-health variants retain their configured preference order.
        return sorted(result,key=lambda s:(s.get('account','primary')!=self.preferred,
                                          self.failures.get((channel,s.get('id')),(0,0))[1]))

    def next_available(self, channel, sources, now):
        return min((self.failures.get((channel,s.get('id')),(now,0))[0] for s in sources),default=now+60)


def retry_interval(reason, snapshot=None):
    snapshot=snapshot or {}
    if reason == 'buffer_budget': return 0
    ended=reason in ('buffering','buffer_budget','eof','error','disconnected','recording_source_ended','spoken_subtitles')
    cache=snapshot.get('demuxer-cache-state') or {}
    ended=ended or (snapshot.get('core-idle') is True and cache.get('eof') is True)
    return 5 if ended else 60


def buffered_audio_stall(snapshot, now):
    """A stuck presentation clock with live buffered audio merits one local retry."""
    snapshot=snapshot or {};cache=snapshot.get('demuxer-cache-state') or {}
    def numeric(value):
        return isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)
    position,audio,checked=snapshot.get('time-pos'),snapshot.get('audio-pts'),snapshot.get('video-checked-at')
    return (all(numeric(v) for v in (position,audio,checked)) and audio-position>=5
            and 0<=now-checked<=20 and snapshot.get('video-black') is False
            and snapshot.get('core-idle') is False and snapshot.get('pause') is False
            and snapshot.get('paused-for-cache') is False and snapshot.get('seeking') is False
            and bool(snapshot.get('current-ao')) and bool(snapshot.get('audio-out-params/samplerate'))
            and cache.get('eof') is False and cache.get('underrun') is False
            and numeric(cache.get('cache-duration')) and cache['cache-duration']>=5
            and numeric(cache.get('raw-input-rate')) and cache['raw-input-rate']>0)
