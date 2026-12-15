"""Recognize provider tracks marked as spoken subtitles, without guessing voices."""


def spoken_audio(track):
    language = str(track.get('lang') or track.get('language') or '').strip().casefold()
    title = str(track.get('title') or '').casefold()
    return language == 'gos' or any(label in title for label in (
        'gesproken ondertitel', 'spoken subtitle'))


def safe_audio(tracks):
    audio = [t for t in tracks if t.get('type') == 'audio']
    safe = [t for t in audio if not spoken_audio(t)]
    chosen = next((t for t in safe if t.get('selected')), safe[0] if safe else None)
    return chosen.get('id') if chosen else None, bool(audio and not safe)
