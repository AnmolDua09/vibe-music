"""Music catalog: live search across Jamendo and Audius, with the local library as a fallback.

Every source returns the same track shape:
    {id, title, artist, url, image, link, license, valence, energy, tags, lang, source}
valence and energy are 0-1 estimates from each source's own metadata, so the matcher
can rank tracks from different sources on the same mood map.
"""
import os
import json
import time
import random
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import requests

ROOT = Path(__file__).parent.parent
JAMENDO_ID = os.getenv("JAMENDO_CLIENT_ID", "")
SOURCES = {s.strip() for s in os.getenv("MUSIC_SOURCES", "jamendo,audius,local").split(",")}
AUDIUS_APP = "mehfil"
CACHE_TTL = 30 * 60
TIMEOUT = 8

# ---------- mood vocab per source ----------

JAMENDO_SPEED = {"verylow": 0.1, "low": 0.3, "medium": 0.5, "high": 0.75, "veryhigh": 0.92}
# vartag: (valence, energy nudge)
JAMENDO_VARTAGS = {
    "happy": (0.85, 0.1), "joyful": (0.9, 0.1), "fun": (0.85, 0.1), "uplifting": (0.8, 0.05),
    "positive": (0.8, 0), "party": (0.9, 0.2), "energetic": (0.7, 0.2), "groovy": (0.75, 0.1),
    "romantic": (0.7, -0.1), "love": (0.7, -0.1), "peaceful": (0.6, -0.2), "relaxing": (0.6, -0.2),
    "calm": (0.55, -0.2), "dreamy": (0.55, -0.15), "chill": (0.6, -0.15), "neutral": (0.5, 0),
    "emotional": (0.4, -0.05), "nostalgic": (0.4, -0.1), "epic": (0.55, 0.2), "melancholic": (0.25, -0.1),
    "sad": (0.15, -0.15), "dark": (0.2, 0.05), "angry": (0.15, 0.25), "aggressive": (0.2, 0.25),
}
AUDIUS_MOODS = {
    "Peaceful": (0.6, 0.15), "Romantic": (0.7, 0.3), "Sentimental": (0.45, 0.3), "Tender": (0.6, 0.25),
    "Easygoing": (0.65, 0.4), "Yearning": (0.35, 0.35), "Sophisticated": (0.55, 0.4),
    "Sensual": (0.6, 0.35), "Cool": (0.6, 0.5), "Gritty": (0.3, 0.7), "Melancholy": (0.2, 0.25),
    "Serious": (0.35, 0.5), "Brooding": (0.2, 0.45), "Fiery": (0.4, 0.85), "Defiant": (0.3, 0.8),
    "Aggressive": (0.15, 0.9), "Rowdy": (0.6, 0.9), "Excited": (0.85, 0.85), "Energizing": (0.75, 0.85),
    "Empowering": (0.75, 0.7), "Stirring": (0.6, 0.65), "Upbeat": (0.85, 0.7),
}
INDIAN_TAGS = {"bollywood", "hindi", "indian", "sufi", "bhangra", "punjabi", "desi", "qawwali", "ghazal"}
HINDI_QUERIES = ["hindi", "bollywood", "hindi lofi", "hindi songs", "punjabi", "sufi"]


def quadrant(v: float, e: float) -> str:
    return ("bright" if v >= 0.5 else "low") + "_" + ("high" if e >= 0.5 else "calm")


JAMENDO_FOR = {
    "bright_high": ["happy", "energetic", "party", "uplifting"],
    "bright_calm": ["relaxing", "peaceful", "romantic", "chill"],
    "low_calm": ["sad", "melancholic", "emotional", "dreamy"],
    "low_high": ["dark", "epic", "angry", "aggressive"],
}
AUDIUS_FOR = {
    "bright_high": ["Upbeat", "Energizing", "Excited", "Rowdy"],
    "bright_calm": ["Romantic", "Peaceful", "Easygoing", "Tender"],
    "low_calm": ["Melancholy", "Sentimental", "Yearning", "Tender"],
    "low_high": ["Fiery", "Brooding", "Defiant", "Gritty"],
}

# ---------- cache ----------

_cache: dict[str, tuple[float, list]] = {}


def cached(key: str, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1]
    try:
        tracks = fn()
    except Exception as e:
        print(f"[catalog] {key} failed:", e)
        return hit[1] if hit else []
    _cache[key] = (time.time(), tracks)
    return tracks


# ---------- sources ----------

def jamendo(tags: list[str], speeds: list[str] | None = None, indian=False) -> list[dict]:
    if not JAMENDO_ID:
        return []
    params = {
        "client_id": JAMENDO_ID, "format": "json", "limit": 50, "include": "musicinfo",
        "audioformat": "mp32", "durationbetween": "90_420", "order": "popularity_total",
        "fuzzytags": "+".join(tags),
    }
    if speeds:
        params["speed"] = "+".join(speeds)
    r = requests.get("https://api.jamendo.com/v3.0/tracks/", params=params, timeout=TIMEOUT)
    r.raise_for_status()
    out = []
    for t in r.json().get("results", []):
        if not t.get("audio"):
            continue
        info = t.get("musicinfo") or {}
        tg = info.get("tags") or {}
        vartags = tg.get("vartags") or []
        all_tags = [x.lower() for x in vartags + (tg.get("genres") or []) + (tg.get("instruments") or [])]
        vals = [JAMENDO_VARTAGS[v][0] for v in vartags if v in JAMENDO_VARTAGS]
        nudges = [JAMENDO_VARTAGS[v][1] for v in vartags if v in JAMENDO_VARTAGS]
        energy = JAMENDO_SPEED.get(info.get("speed"), 0.5) + (sum(nudges) / len(nudges) if nudges else 0)
        is_indian = indian or bool(INDIAN_TAGS & set(all_tags)) or info.get("lang") in {"hi", "pa", "ur"}
        out.append({
            "id": f"jm:{t['id']}", "title": t["name"], "artist": t["artist_name"],
            "url": t["audio"], "image": t.get("image") or t.get("album_image") or "",
            "link": t.get("shareurl", ""), "license": t.get("license_ccurl", ""),
            "valence": round(sum(vals) / len(vals), 2) if vals else 0.5,
            "energy": round(min(max(energy, 0), 1), 2),
            "tags": all_tags, "lang": "hi" if is_indian else (info.get("lang") or ""),
            "source": "Jamendo",
        })
    return out


def audius(query: str, moods: list[str]) -> list[dict]:
    out = []
    for mood in moods:
        r = requests.get("https://api.audius.co/v1/tracks/search", params={
            "query": query, "mood": mood, "app_name": AUDIUS_APP, "limit": 25,
        }, timeout=TIMEOUT)
        r.raise_for_status()
        for t in r.json().get("data", []):
            # skip hour-long mixes and clips
            if not t.get("is_streamable", True) or not (90 <= t.get("duration", 0) <= 480):
                continue
            v, e = AUDIUS_MOODS.get(t.get("mood") or "", (0.5, 0.5))
            out.append({
                "id": f"au:{t['id']}", "title": t["title"], "artist": t["user"]["name"],
                "url": f"https://api.audius.co/v1/tracks/{t['id']}/stream?app_name={AUDIUS_APP}",
                "image": (t.get("artwork") or {}).get("480x480", ""),
                "link": f"https://audius.co{t.get('permalink', '')}", "license": "",
                "valence": v, "energy": e,
                "tags": [x.lower() for x in [t.get("mood") or "", t.get("genre") or ""] if x],
                "lang": "hi", "source": "Audius",
            })
    return out


def local() -> list[dict]:
    path = ROOT / "songs.json"
    if not path.exists():
        return []
    audio_dir = ROOT / "frontend" / "public" / "songs"
    out = []
    for s in json.loads(path.read_text()):
        if not (audio_dir / s["file"]).exists():
            continue
        out.append({
            "id": f"lc:{s['id']}", "title": s["title"], "artist": s["artist"],
            "url": f"/songs/{s['file']}", "image": "", "link": "", "license": s.get("license", ""),
            "valence": s["valence"], "energy": s["energy"], "tags": s.get("tags", []),
            "lang": "", "source": "Library",
        })
    return out


# ---------- matching ----------

def speeds_for(energy: float) -> list[str]:
    names = list(JAMENDO_SPEED)
    i = min(range(len(names)), key=lambda k: abs(JAMENDO_SPEED[names[k]] - energy))
    return names[max(0, i - 1): i + 2]


def candidates(vibe: dict, music_lang: str) -> list[dict]:
    """music_lang: 'hindi', 'english' or 'both'."""
    v, e = vibe["valence"], vibe["energy"]
    q = quadrant(v, e)
    jobs = []
    if music_lang in ("english", "both"):
        if "jamendo" in SOURCES:
            jt = JAMENDO_FOR[q]
            jobs.append((f"jm|{q}|{','.join(speeds_for(e))}", lambda: jamendo(jt, speeds_for(e))))
        if "local" in SOURCES:
            jobs.append(("local", local))
    if music_lang in ("hindi", "both"):
        if "audius" in SOURCES:
            query = random.choice(HINDI_QUERIES)
            moods = AUDIUS_FOR[q][:2]
            jobs.append((f"au|{query}|{q}", lambda: audius(query, moods)))
        if "jamendo" in SOURCES:
            tags = ["bollywood", "hindi", "indian", "sufi", "bhangra"]
            jobs.append(("jm|indian", lambda: jamendo(tags, indian=True)))
    with ThreadPoolExecutor(max_workers=4) as ex:
        results = list(ex.map(lambda job: cached(*job), jobs))
    return [t for batch in results for t in batch]


def pick(vibe: dict, exclude: set[str], music_lang: str = "both") -> dict | None:
    pool = candidates(vibe, music_lang)
    if not pool:  # offline or every source failed: use whatever is on disk
        pool = local()
    if not pool:
        return None
    fresh = [t for t in pool if t["id"] not in exclude and t["title"] not in exclude] or pool
    tags = set(vibe.get("mood_tags", []))

    def score(t):
        s = abs(t["valence"] - vibe["valence"]) + abs(t["energy"] - vibe["energy"])
        s -= 0.08 * len(tags & set(t["tags"]))
        if music_lang == "hindi" and t["lang"] != "hi":
            s += 0.4
        return s + random.uniform(0, 0.08)  # a little variety between near-equal matches

    return random.choice(sorted(fresh, key=score)[:5])
