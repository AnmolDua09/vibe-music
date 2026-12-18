import os
import json
import time
import tempfile
from collections import deque

import numpy as np
import requests
import librosa
from dotenv import load_dotenv
from fastapi import FastAPI, UploadFile, File, Form
from pydantic import BaseModel
from fastapi.middleware.cors import CORSMiddleware
from faster_whisper import WhisperModel
from faster_whisper.audio import decode_audio
from google import genai
from google.genai import types

load_dotenv()

import catalog  # noqa: E402  (reads env vars at import)

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

SR = 16000
MIN_CLIP_S = 3
# Copy the current Flash model name from AI Studio if this one errors.
VIBE_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

# "small" is fast; "medium" understands Hindi and Hinglish noticeably better.
whisper = WhisperModel(os.getenv("WHISPER_MODEL", "small"), device="cpu", compute_type="int8")
LLM_BACKEND = os.getenv("LLM_BACKEND", "gemini")  # "gemini" or "ollama"
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2:3b")
client = None
if LLM_BACKEND == "gemini":
    client = genai.Client(
        api_key=os.environ["GEMINI_API_KEY"],
        http_options=types.HttpOptions(api_version="v1beta"),
    )
SYSTEM_PROMPT = """You infer the mood of a conversation for a music app used in India.
The transcript may be English, Hindi (Devanagari or Roman script) or Hinglish (both mixed).
Read the meaning in whatever language it is in; speech-to-text errors are common, so go by the overall sense.
Input: a transcript plus acoustic features (loudness, pitch variation, speech rate).
Output ONLY JSON: {"valence": 0-1, "energy": 0-1, "mood_tags": [2-4 lowercase English words],
"caption": "3-6 word English description of the room's vibe"}
valence: 0 = angry/sad/tense, 0.5 = neutral or calm, 1 = joyful/excited. Calm is NOT low valence.
energy: 0 = whispering/very calm, 1 = shouting/hyped.
Loudness_mean guide: <0.02 quiet, ~0.05 normal, >0.1 loud. Trust the acoustics for energy.
Judge the speaker's feelings, not how lively the words sound. Examples:
"भाई ऑफिस में बहुत टेंशन थी, बॉस ने डांटा, I am so done" -> stressed, frustrated (valence 0.2)
"yaar aaj bahut maza aaya, party karte hain!" -> excited, festive (valence 0.9)
"मन उदास है, किसी की याद आ रही है" -> sad, nostalgic (valence 0.2)
"chill karte hain, chai peete hain, aaram se" -> relaxed, cozy (valence 0.65, low energy)"""

# Valence of common mood words. Small local models often return 0.5 for non-English
# text even when their tags are right, so the tags pull valence toward their meaning.
TAG_VALENCE = {k: v for k, (v, _) in catalog.JAMENDO_VARTAGS.items()} | {
    "excited": 0.9, "exciting": 0.9, "celebrate": 0.9, "celebratory": 0.9, "festive": 0.9,
    "playful": 0.8, "cheerful": 0.85, "cozy": 0.65, "warm": 0.7, "friendly": 0.7, "hopeful": 0.7,
    "content": 0.65, "focused": 0.5, "serious": 0.4, "bored": 0.35, "tired": 0.35,
    "lonely": 0.2, "sorrowful": 0.15, "grief": 0.1, "heartbroken": 0.1, "upset": 0.2,
    "tense": 0.25, "stressed": 0.25, "anxious": 0.25, "frustrated": 0.2, "annoyed": 0.25,
}

# Recent loudness of real speech clips; adapts to your mic and room.
loud_history = deque(maxlen=20)


def detect_lang(y: np.ndarray) -> str:
    """'en', 'hi' or 'mixed'. Whisper often labels Hindi speech as Urdu, so the two are pooled."""
    _, _, probs = whisper.detect_language(y, vad_filter=True)
    p = dict(probs)
    en = p.get("en", 0)
    hi = p.get("hi", 0) + p.get("ur", 0) + p.get("pa", 0)
    if hi > 0.2 and en > 0.2:
        return "mixed"
    return "hi" if hi > en else "en"


def transcribe(y: np.ndarray) -> tuple[str, str]:
    lang = detect_lang(y)
    # Hinglish transcribes best as Hindi: English words come out as-is or transliterated.
    segments, _ = whisper.transcribe(
        y, vad_filter=True, language="en" if lang == "en" else "hi",
        initial_prompt=None if lang == "en" else "हाँ yaar, चलो बात करते हैं। That's so nice!",
    )
    return " ".join(s.text.strip() for s in segments), lang


def music_lang_for(pref: str, spoken: str) -> str:
    """pref from the UI: auto, hindi, english, both. auto follows the room's language."""
    if pref in ("hindi", "english", "both"):
        return pref
    return {"hi": "hindi", "mixed": "both", "en": "english"}.get(spoken, "both")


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
            "mood_tags": ["neutral"], "caption": "", "source": "fallback"}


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
            vibe["mood_tags"] = [str(t).lower() for t in vibe.get("mood_tags", [])][:4]
            vibe["caption"] = str(vibe.get("caption", ""))[:60]
            known = [TAG_VALENCE[t] for t in vibe["mood_tags"] if t in TAG_VALENCE]
            if known:
                vibe["valence"] = round(0.4 * vibe["valence"] + 0.6 * sum(known) / len(known), 2)
            vibe["source"] = "llm"
            return vibe
        except Exception as e:
            print(f"LLM error (attempt {attempt + 1}):", e)
            time.sleep(1)
    return fallback_vibe(features)


@app.post("/analyze")
def analyze(audio: UploadFile = File(...), exclude: str = Form(""), music: str = Form("auto")):
    data = audio.file.read()
    with tempfile.NamedTemporaryFile(suffix=".webm", delete=False) as f:
        f.write(data)
        path = f.name
    try:
        y = decode_audio(path, sampling_rate=SR)
    finally:
        os.remove(path)  # privacy: never keep recordings
    if len(y) / SR < MIN_CLIP_S:  # leftover partial window (e.g. right after pressing Stop)
        return {"transcript": "", "lang": None, "vibe": None, "song": None}

    text, lang = transcribe(y)
    features = extract_features(y, text)
    vibe = infer_vibe(text, features)

    # update the loudness baseline only with clips that contain real speech
    if len(text.split()) >= 3:
        loud_history.append(features["loudness_mean"])

    # silence or LLM failure: don't suggest, so the current song keeps playing
    song = None
    if vibe["source"] == "llm":
        song = catalog.pick(vibe, set(filter(None, exclude.split(","))), music_lang_for(music, lang))
    return {"transcript": text, "lang": lang, "features": features, "vibe": vibe, "song": song}


class NextRequest(BaseModel):
    valence: float = 0.55
    energy: float = 0.4
    mood_tags: list[str] = []
    music: str = "auto"
    lang: str | None = None
    exclude: list[str] = []


@app.post("/next")
def next_song(req: NextRequest):
    """A song for a known vibe: the first song on start, Skip, and when a song ends."""
    vibe = {"valence": req.valence, "energy": req.energy, "mood_tags": req.mood_tags}
    return {"song": catalog.pick(vibe, set(req.exclude), music_lang_for(req.music, req.lang or "mixed"))}


@app.get("/health")
def health():
    return {"ok": True, "llm": LLM_BACKEND, "sources": sorted(catalog.SOURCES)}


@app.on_event("startup")
def warm_catalog():
    """Fill the search cache in the background so the first song starts fast."""
    import threading
    vibes = [(0.6, 0.4), (0.8, 0.8), (0.3, 0.3)]
    threading.Thread(target=lambda: [catalog.candidates({"valence": v, "energy": e}, "both")
                                     for v, e in vibes], daemon=True).start()
