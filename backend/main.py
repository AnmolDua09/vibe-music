import os
import json
import time
import random
import tempfile
from collections import deque
from pathlib import Path

import numpy as np
import requests
import librosa
from dotenv import load_dotenv
from fastapi import FastAPI, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from faster_whisper import WhisperModel
from faster_whisper.audio import decode_audio
from google import genai
from google.genai import types

load_dotenv()

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

SR = 16000
MIN_CLIP_S = 5
# Copy the current Flash model name from AI Studio if this one errors.
VIBE_MODEL = "gemini-2.5-flash"

whisper = WhisperModel("small", device="cpu", compute_type="int8")
LLM_BACKEND = os.getenv("LLM_BACKEND", "gemini")  # "gemini" or "ollama"
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2:3b")
client = None
if LLM_BACKEND == "gemini":
    client = genai.Client(
        api_key=os.environ["GEMINI_API_KEY"],
        http_options=types.HttpOptions(api_version="v1beta"),
    )
SONGS = json.loads((Path(__file__).parent.parent / "songs.json").read_text())

SYSTEM_PROMPT = """You infer the mood of a conversation for a music app.
Input: a transcript plus acoustic features (loudness, pitch variation, speech rate).
Output ONLY JSON: {"valence": 0-1, "energy": 0-1, "mood_tags": [2-4 lowercase words]}
valence: 0 = angry/sad/tense, 0.5 = neutral or calm, 1 = joyful/excited. Calm is NOT low valence.
energy: 0 = whispering/very calm, 1 = shouting/hyped.
Loudness_mean guide: <0.02 quiet, ~0.05 normal, >0.1 loud. Trust the acoustics for energy."""

# Recent loudness of real speech clips; adapts to your mic and room.
loud_history = deque(maxlen=20)


def pick_song(vibe: dict, exclude: set):
    tags = set(vibe.get("mood_tags", []))

    def score(s):
        return (abs(s["valence"] - vibe["valence"])
                + abs(s["energy"] - vibe["energy"])
                - 0.1 * len(tags & set(s["tags"])))

    pool = [s for s in SONGS if s["id"] not in exclude] or SONGS
    return random.choice(sorted(pool, key=score)[:3])


def extract_features(y: np.ndarray, text: str) -> dict:
    duration = len(y) / SR
    rms = librosa.feature.rms(y=y)[0]
    f0 = librosa.yin(y, fmin=70, fmax=400, sr=SR)
    n = min(len(rms), len(f0))
    voiced = rms[:n] > max(0.01, 0.5 * float(np.mean(rms)))
    f0 = f0[:n][voiced]
    words = len(text.split())
    return {
        "duration_s": round(duration, 1),
        "loudness_mean": round(float(np.mean(rms)), 4),
        "loudness_peak": round(float(np.max(rms)), 4),
        "pitch_std_hz": round(float(np.std(f0)), 1) if len(f0) else 0.0,
        "speech_rate_wps": round(words / max(duration, 1), 2),
    }


def acoustic_energy(features: dict) -> float:
    """0-1 energy from audio alone, relative to your recent baseline."""
    base = float(np.median(loud_history)) if len(loud_history) >= 3 else 0.04
    ratio = features["loudness_mean"] / max(base, 0.005)  # 1.0 = normal for you
    loud = float(np.clip(ratio / 2, 0, 1))
    rate = min(features["speech_rate_wps"] / 4, 1)
    return 0.6 * loud + 0.4 * rate


def fallback_vibe(features: dict) -> dict:
    """Used when there's no transcript or the LLM call fails."""
    return {"valence": 0.5, "energy": round(acoustic_energy(features), 2),
            "mood_tags": ["neutral"], "source": "fallback"}


def call_llm(transcript: str, features: dict) -> str:
    prompt = f"{SYSTEM_PROMPT}\n\nTranscript: {transcript}\nFeatures: {json.dumps(features)}"
    if LLM_BACKEND == "ollama":
        r = requests.post(
            "http://localhost:11434/api/chat",
            json={
                "model": OLLAMA_MODEL,
                "stream": False,
                "format": "json",
                "options": {"temperature": 0.2},
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=60,
        )
        r.raise_for_status()
        return r.json()["message"]["content"]
    resp = client.models.generate_content(
        model=VIBE_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.2,
        ),
    )
    return resp.text


def infer_vibe(transcript: str, features: dict) -> dict:
    # Swap this function's body later to use Ollama; nothing else changes.
    if len(transcript.split()) < 3:
        return fallback_vibe(features)
    for attempt in range(2):
        try:
            raw = call_llm(transcript, features)
            if not raw:
                print("LLM returned an empty response")
                break
            vibe = json.loads(raw)
            vibe["valence"] = float(np.clip(vibe["valence"], 0, 1))
            vibe["energy"] = float(np.clip(vibe["energy"], 0, 1))
            vibe["energy"] = round(0.5 * vibe["energy"] + 0.5 * acoustic_energy(features), 2)
            vibe["source"] = "llm"
            return vibe
        except Exception as e:
            print(f"LLM error (attempt {attempt + 1}):", e)
            time.sleep(1)
    return fallback_vibe(features)


@app.post("/analyze")
def analyze(audio: UploadFile = File(...), exclude: str = Form("")):
    data = audio.file.read()
    with tempfile.NamedTemporaryFile(suffix=".webm", delete=False) as f:
        f.write(data)
        path = f.name
    try:
        y = decode_audio(path, sampling_rate=SR)
        segments, _ = whisper.transcribe(y, vad_filter=True, language="en")
        text = " ".join(s.text.strip() for s in segments)
        features = extract_features(y, text)

        # leftover partial window (e.g. right after pressing Stop): ignore
        if features["duration_s"] < MIN_CLIP_S:
            return {"transcript": text, "features": features,
                    "vibe": fallback_vibe(features), "song": None}

        vibe = infer_vibe(text, features)

        # update the loudness baseline only with clips that contain real speech
        if len(text.split()) >= 3:
            loud_history.append(features["loudness_mean"])

        skip = {int(i) for i in exclude.split(",") if i}
        # silence or LLM failure: don't suggest, so the current song keeps playing
        song = pick_song(vibe, skip) if vibe["source"] == "llm" else None
        return {"transcript": text, "features": features, "vibe": vibe, "song": song}
    finally:
        os.remove(path)  # privacy: never keep recordings


@app.get("/songs")
def list_songs():
    return SONGS
