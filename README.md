# Vibe Music

Leave your phone aside and talk. Vibe Music listens in short windows, reads the mood of the conversation, and plays a matching song.

<!-- add a screenshot or demo GIF here -->

## How it works

```mermaid
flowchart LR
    A[Mic, 15s window] --> B[faster-whisper transcript]
    A --> C[librosa: loudness, pitch, speech rate]
    B --> D[LLM: valence, energy, mood tags]
    C --> D
    D --> E[Song matcher]
    E --> F[Crossfade playback]
```

1. The browser records a short window and sends it to the backend.
2. The backend transcribes it locally (Whisper) and measures loudness, pitch variation and speech rate.
3. An LLM turns the transcript plus acoustics into valence (sad to happy) and energy (calm to intense). Energy is blended with the measured loudness, relative to your own recent baseline.
4. Songs are tagged on the same two axes (measured from the audio with librosa). The closest match plays, avoiding recent repeats.
5. Big mood shifts switch songs right away, with a crossfade. Small ones wait for the current song to end.

## Privacy

- Audio is decoded in memory and the temporary file is deleted immediately. Recordings are never stored.
- Transcription runs locally.
- With `LLM_BACKEND=ollama`, everything stays on your machine. With `LLM_BACKEND=gemini`, transcripts are sent to Google's API, so only use that with your own test speech.
- Recording other people requires their consent, and laws differ by region.

## Setup

```bash
# backend
cd backend && python3 -m venv .venv && source .venv/bin/activate
pip install fastapi "uvicorn[standard]" python-multipart faster-whisper librosa numpy \
            python-dotenv requests google-genai
# .env: GEMINI_API_KEY=... (or LLM_BACKEND=ollama), JAMENDO_CLIENT_ID=...
python fetch_songs.py      # downloads a Creative Commons library from Jamendo
python analyze_songs.py    # measures energy and valence from the audio
python -m uvicorn main:app --reload --port 8000

# frontend
cd frontend && npm install && npm run dev
```

## Stack
React (Vite), FastAPI, faster-whisper, librosa, Gemini or Ollama, Jamendo (CC music).

## Limitations
- Background TV or music confuses the transcript.
- Major/minor and tempo are rough proxies for song valence.
- Jamendo tracks are Creative Commons: keep attribution, and check each license before commercial use.

## Roadmap
Spotify integration (OAuth, Web Playback SDK, Premium required).
