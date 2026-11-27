import os, json, shutil
from pathlib import Path
import requests
from dotenv import load_dotenv

load_dotenv()
CID = os.environ["JAMENDO_CLIENT_ID"]
ROOT = Path(__file__).parent.parent
OUT = ROOT / "frontend" / "public" / "songs"
OUT.mkdir(parents=True, exist_ok=True)

# Jamendo tag: (valence, energy, how many tracks). Starting guesses, refined later.
MOODS = {
    "chill": (0.6, 0.2, 5), "relaxing": (0.6, 0.15, 5), "calm": (0.5, 0.15, 4),
    "happy": (0.85, 0.6, 5), "upbeat": (0.85, 0.8, 5), "party": (0.9, 0.9, 4),
    "energetic": (0.7, 0.9, 5), "romantic": (0.7, 0.3, 4), "dreamy": (0.55, 0.25, 4),
    "sad": (0.15, 0.2, 5), "melancholic": (0.25, 0.25, 4), "dark": (0.15, 0.7, 4),
    "epic": (0.5, 0.85, 4), "motivational": (0.8, 0.7, 3),
}

songs, seen = [], set()
for tag, (valence, energy, n) in MOODS.items():
    r = requests.get("https://api.jamendo.com/v3.0/tracks/", params={
        "client_id": CID, "format": "json", "limit": n * 4, "tags": tag,
        "audioformat": "mp32", "order": "popularity_total",
    }, timeout=30)
    results = r.json().get("results", [])
    got = 0
    for t in results:
        if got >= n:
            break
        # 60s-6min tracks only, skip duplicates and tracks with no audio URL
        if t["id"] in seen or not t.get("audio") or not (60 <= int(t["duration"]) <= 360):
            continue
        sid = len(songs) + 1
        fname = f"song{sid}.mp3"
        try:
            audio = requests.get(t["audio"], timeout=60)
            audio.raise_for_status()
        except Exception as e:
            print("  skip", t["name"], e)
            continue
        (OUT / fname).write_bytes(audio.content)
        seen.add(t["id"])
        songs.append({
            "id": sid, "title": t["name"], "artist": t["artist_name"], "file": fname,
            "valence": valence, "energy": energy, "tags": [tag],
            "license": t.get("license_ccurl", ""),
        })
        got += 1
        print(f"[{tag}] {t['name']} - {t['artist_name']}")
    print(f"{tag}: {got}/{n}")

songs_path = ROOT / "songs.json"
if songs_path.exists():
    shutil.copy(songs_path, ROOT / "songs.json.bak")
songs_path.write_text(json.dumps(songs, indent=2))
print(f"\nWrote {len(songs)} songs to {songs_path}")
