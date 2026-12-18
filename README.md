# Mehfil · महफ़िल

**Music that reads the room.** Leave your phone aside and talk, in Hindi, English or Hinglish. Mehfil listens in short windows, works out the mood of the conversation, and plays a song to match. When the mood shifts, the music follows.

<!-- add a screenshot or demo GIF here -->

## What it does

- **Understands Hindi and English.** Whisper detects whether the room is speaking English, Hindi or a mix, and transcribes accordingly. The mood model is prompted with bilingual examples, so "boss ne daanta, I'm so done" reads as stressed, not lively.
- **A huge catalog, no downloads.** Songs are searched live: Jamendo (hundreds of thousands of Creative Commons tracks) for the global catalog, and Audius plus Jamendo's Indian tags for Hindi, Punjabi and Bollywood-style music. The local library is the offline fallback.
- **Music follows your language.** On *Auto*, a Hindi conversation gets Hindi music and an English one gets the global catalog; Hinglish gets both. You can pin it to हिंदी, English or Both.
- **Zero friction.** Music starts the moment you tap (picked for the time of day), the first mood read comes after 6 seconds, and the rest every 10. Silent stretches are skipped in the browser, so nothing is uploaded or processed. Songs keep coming on their own; Skip, Mute and keyboard shortcuts (Space, →, M) and lock-screen controls work.

## How it works

```mermaid
flowchart LR
    A[Mic, 6-10s windows] -->|silence skipped in browser| B[Whisper: detect en / hi, transcribe]
    A --> C[librosa: loudness, pitch, speech rate]
    B --> D[LLM: valence, energy, mood tags, caption]
    C --> D
    D --> E[Live search: Jamendo + Audius + local]
    E --> F[Crossfade playback]
```

1. The browser records a short window. If nobody spoke, it is dropped right there.
2. The backend detects the spoken language (Hindi and Urdu are pooled, since Whisper confuses them), transcribes locally and measures loudness, pitch variation and speech rate.
3. An LLM turns the transcript and acoustics into valence (sad to happy), energy (calm to intense), mood tags and a short caption. Energy is blended with measured loudness relative to your own baseline; valence is checked against the mood tags.
4. The catalog searches each source for that mood quadrant (and language), estimates every track's valence and energy from its metadata, and picks among the closest matches, avoiding recent repeats.
5. Big mood shifts switch songs right away with a crossfade. Small ones queue the next song.

## Run it

```bash
./run.sh
```

That starts Ollama (if it's your LLM), the backend and the frontend, and opens the app.

First-time setup:

```bash
cd backend && python3 -m venv .venv && source .venv/bin/activate
pip install fastapi "uvicorn[standard]" python-multipart faster-whisper librosa numpy \
            python-dotenv requests google-genai
cd ../frontend && npm install
```

`backend/.env`:

```
JAMENDO_CLIENT_ID=...        # free at devportal.jamendo.com
LLM_BACKEND=ollama           # or gemini, with GEMINI_API_KEY=...
OLLAMA_MODEL=llama3.2:3b     # a larger multilingual model reads Hindi better
WHISPER_MODEL=small          # "medium" is noticeably better for Hindi and Hinglish, but slower
MUSIC_SOURCES=jamendo,audius,local
```

Optional offline library: `python fetch_songs.py && python analyze_songs.py` downloads and analyzes a set of Jamendo tracks.

## Privacy

- Silent windows never leave the browser. Audio with speech is decoded in memory and the temp file is deleted immediately; recordings are never stored.
- Transcription runs locally. With `LLM_BACKEND=ollama`, everything stays on your machine. With `gemini`, transcripts go to Google's API.
- Recording other people requires their consent, and laws differ by region.

## Stack
React (Vite), FastAPI, faster-whisper, librosa, Ollama or Gemini, Jamendo and Audius APIs.

## Limitations
- Background TV or music can confuse the transcript.
- Track mood comes from each source's tags, which are rough.
- Jamendo tracks are Creative Commons: keep attribution and check licenses before commercial use. Audius is open to any uploader, so some Hindi results are fan uploads of commercial songs; set `MUSIC_SOURCES=jamendo,local` to use only licensed music.

## Roadmap
Spotify integration (OAuth, Web Playback SDK, Premium) for mainstream Bollywood and English catalogs.
