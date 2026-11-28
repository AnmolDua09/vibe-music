import json
import shutil
from pathlib import Path

import numpy as np
import librosa
from faster_whisper.audio import decode_audio  # same decoder as the main app

ROOT = Path(__file__).parent.parent
SONGS_PATH = ROOT / "songs.json"
AUDIO_DIR = ROOT / "frontend" / "public" / "songs"
SR = 22050

# Krumhansl-Schmuckler key profiles: tells major from minor
MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def estimate_major(y) -> float:
    chroma = librosa.feature.chroma_stft(y=y, sr=SR).mean(axis=1)
    maj = max(np.corrcoef(np.roll(chroma, -k), MAJOR)[0, 1] for k in range(12))
    mnr = max(np.corrcoef(np.roll(chroma, -k), MINOR)[0, 1] for k in range(12))
    return 1.0 if maj >= mnr else 0.0


def analyze(path: Path) -> dict:
    y = decode_audio(str(path), sampling_rate=SR)
    mid = len(y) // 2
    seg = y[max(0, mid - 30 * SR): mid + 30 * SR]  # 60s from the middle
    tempo, _ = librosa.beat.beat_track(y=seg, sr=SR)
    return {
        "tempo": float(np.atleast_1d(tempo)[0]),
        "rms": float(librosa.feature.rms(y=seg).mean()),
        "bright": float(librosa.feature.spectral_centroid(y=seg, sr=SR).mean()),
        "onset": float(librosa.onset.onset_strength(y=seg, sr=SR).mean()),
        "major": estimate_major(seg),
    }


def rank01(vals):
    """Spread values evenly over 0-1 across the library."""
    order = np.argsort(np.argsort(vals))
    return order / max(len(vals) - 1, 1)


songs = json.loads(SONGS_PATH.read_text())
backup = ROOT / "songs.json.pre-analysis"
if not backup.exists():
    shutil.copy(SONGS_PATH, backup)

feats = []
for s in songs:
    try:
        feats.append(analyze(AUDIO_DIR / s["file"]))
        print("analyzed", s["file"])
    except Exception as e:
        print("skip", s["file"], e)
        feats.append(None)

ok = [i for i, f in enumerate(feats) if f]
col = lambda k: np.array([feats[i][k] for i in ok])
r_tempo, r_rms, r_onset, r_bright = map(rank01, (col("tempo"), col("rms"), col("onset"), col("bright")))
major = col("major")

for j, i in enumerate(ok):
    s = songs[i]
    # keep the original tag-based guesses so re-running never compounds
    s.setdefault("prior_valence", s["valence"])
    s.setdefault("prior_energy", s["energy"])
    s.setdefault("base_tags", s["tags"])

    e_audio = 0.35 * r_rms[j] + 0.35 * r_onset[j] + 0.30 * r_tempo[j]
    v_audio = 0.40 * major[j] + 0.35 * r_bright[j] + 0.25 * r_tempo[j]
    s["energy"] = round(0.5 * s["prior_energy"] + 0.5 * e_audio, 2)
    s["valence"] = round(0.5 * s["prior_valence"] + 0.5 * v_audio, 2)
    s["tempo"] = round(feats[i]["tempo"])

    extra = []
    if s["energy"] >= 0.7:
        extra += ["energetic", "intense", "fast"]
    elif s["energy"] <= 0.3:
        extra += ["calm", "slow", "relaxed"]
    if s["valence"] >= 0.7:
        extra += ["happy", "upbeat", "joyful"]
    elif s["valence"] <= 0.3:
        extra += ["sad", "dark", "reflective"]
    if 0.4 <= s["valence"] <= 0.6 and s["energy"] <= 0.4:
        extra += ["neutral", "focused"]
    s["tags"] = list(dict.fromkeys(s["base_tags"] + extra))

SONGS_PATH.write_text(json.dumps(songs, indent=2))

print("\n  energy valence tempo  title")
for s in sorted((songs[i] for i in ok), key=lambda x: x["energy"]):
    print(f"  {s['energy']:.2f}   {s['valence']:.2f}   {s['tempo']:>4}  {s['title']} - {s['artist']}")
print(f"\nUpdated {len(ok)}/{len(songs)} songs. Backup: {backup.name}")
