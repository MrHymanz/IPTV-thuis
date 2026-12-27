"""YouTube quality caps; selections never silently allow streams above the cap."""
QUALITIES = (('auto', 'Beste beschikbaar (tot 1080p)'), ('1080', '1080p'),
             ('720', '720p'), ('480', '480p'), ('360', '360p'))


def quality(value):
    return value if value in dict(QUALITIES) else 'auto'


def format_selector(value):
    height = 1080 if quality(value) == 'auto' else int(value)
    # Prefer H.264 only at the requested resolution. Preferring H.264 at any
    # resolution could select 360p even when 1080p exists with another codec.
    return (f'bestvideo[height={height}][vcodec^=avc1]+bestaudio/'
            f'best[height={height}][vcodec^=avc1]/'
            f'bestvideo[height={height}]+bestaudio/best[height={height}]/'
            f'bestvideo[height<={height}]+bestaudio/best[height<={height}]')
