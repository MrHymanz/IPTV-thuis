"""Reject conflicting numbered Ziggo Sport identities, even with shared EPG IDs."""
import re
import unicodedata

ZIGGO_EPGS = tuple('ziggosport'+suffix+'.nl' for suffix in ('','voetbal','racing','tennis','docu','golf'))


def ziggo_number(name):
    original = str(name or '')
    # These are provider duplicate annotations, not trustworthy channel numbers.
    if re.search(r'(?:HD|FHD)\s*[²³]$', original, re.I): return None
    text = unicodedata.normalize('NFKC', original).upper()
    text = re.sub(r'^.*?[|:]\s*', '', text)
    text = re.sub(r'(?<!\d)(?:4K|8K)\b', ' ', text)
    text = re.sub(r'\b(?:FHD|UHD|HD|SD|LQ|ULTRA|RAW|HEVC|H264|H265|VIP|50FPS|60FPS)\b', ' ', text)
    text = re.sub(r'[^A-Z0-9 ]', ' ', text)
    match = re.fullmatch(r'\s*ZIGGO\s*SPORT\s*(\d{1,2})?\s*', text)
    return int(match[1] or 1) if match else None


def favorite_number(favorite):
    return ziggo_number(favorite.get('label')) or ziggo_number(favorite.get('name'))


def compatible(favorite, source):
    expected = favorite_number(favorite)
    actual = ziggo_number(source.get('name'))
    # An explicitly selected, ambiguously named canonical input remains valid.
    # Automatic alternatives must identify the same numbered channel.
    return (expected is None or actual == expected
            or (actual is None and bool(favorite.get('id')) and source.get('id') == favorite.get('id')))
