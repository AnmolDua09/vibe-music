import { useEffect, useRef, useState } from "react";

const WINDOW_MS = 15000;
const FADE_MS = 2500;
const SHIFT_THRESHOLD = 0.5; // valence + energy change that forces an immediate switch
const API = "http://localhost:8000";

export default function Recorder() {
  const [listening, setListening] = useState(false);
  const [vibe, setVibe] = useState(null);
  const [nowPlaying, setNowPlaying] = useState(null);
  const streamRef = useRef(null);
  const recRef = useRef(null);
  const activeRef = useRef(false);
  const decksRef = useRef([]);
  const deckIdx = useRef(0);
  const fadingRef = useRef(false);
  const nextSongRef = useRef(null);
  const lastVibeRef = useRef(null);
  const recentRef = useRef([]);
  const playingRef = useRef(false);

  function crossfadeTo(song) {
    const a = decksRef.current[deckIdx.current];
    const b = decksRef.current[1 - deckIdx.current];
    fadingRef.current = true;
    playingRef.current = true;
    nextSongRef.current = null;
    recentRef.current = [...recentRef.current, song.id].slice(-5);
    setNowPlaying(song);
    b.src = `/songs/${song.file}`;
    b.volume = 0;
    b.play().catch(console.error);
    const steps = 25;
    let n = 0;
    const t = setInterval(() => {
      n++;
      b.volume = Math.min(n / steps, 1);
      a.volume = Math.max(1 - n / steps, 0);
      if (n >= steps) {
        clearInterval(t);
        a.pause();
        deckIdx.current = 1 - deckIdx.current;
        fadingRef.current = false;
      }
    }, FADE_MS / steps);
  }

  useEffect(() => {
    decksRef.current = [new Audio(), new Audio()];
    decksRef.current.forEach((d, i) => {
      // start the next song while the current one is ending
      d.ontimeupdate = () => {
        if (i !== deckIdx.current || fadingRef.current || !nextSongRef.current) return;
        if (d.duration && d.duration - d.currentTime < FADE_MS / 1000 + 0.5) {
          crossfadeTo(nextSongRef.current);
        }
      };
      d.onended = () => {
        if (i === deckIdx.current && !fadingRef.current && nextSongRef.current) {
          crossfadeTo(nextSongRef.current);
        }
      };
    });
    return () => decksRef.current.forEach((d) => d.pause());
  }, []);

  const recordWindow = () =>
    new Promise((resolve) => {
      const rec = new MediaRecorder(streamRef.current);
      recRef.current = rec;
      const chunks = [];
      rec.ondataavailable = (e) => chunks.push(e.data);
      rec.onstop = () => resolve(new Blob(chunks, { type: rec.mimeType }));
      rec.start();
      setTimeout(() => rec.state !== "inactive" && rec.stop(), WINDOW_MS);
    });

  const send = async (blob) => {
    const fd = new FormData();
    fd.append("audio", blob, "clip.webm");
    fd.append("exclude", recentRef.current.join(","));
    const res = await fetch(`${API}/analyze`, { method: "POST", body: fd });
    const data = await res.json();
    console.log("backend:", data);
    if (!data.song) return; // silence, short clip, or LLM failure: keep current vibe and song
    setVibe(data.vibe);

    const prev = lastVibeRef.current;
    lastVibeRef.current = data.vibe;
    const shift = prev
      ? Math.abs(prev.valence - data.vibe.valence) + Math.abs(prev.energy - data.vibe.energy)
      : Infinity;

    if (fadingRef.current) {
      nextSongRef.current = data.song;
    } else if (!playingRef.current || shift > SHIFT_THRESHOLD) {
      crossfadeTo(data.song); // first song, or the mood changed a lot
    } else {
      nextSongRef.current = data.song; // same mood: wait for the current song to end
    }
  };

  const start = async () => {
    streamRef.current = await navigator.mediaDevices.getUserMedia({ audio: true });
    activeRef.current = true;
    setListening(true);
    while (activeRef.current) {
      const blob = await recordWindow();
      if (blob.size === 0) break;
      send(blob);
    }
  };

  const stop = () => {
    activeRef.current = false;
    setListening(false);
    recRef.current?.state !== "inactive" && recRef.current?.stop();
    streamRef.current?.getTracks().forEach((t) => t.stop());
    decksRef.current.forEach((d) => d.pause());
    nextSongRef.current = null;
    playingRef.current = false;
    lastVibeRef.current = null;
  };

  return (
    <div style={{ padding: 24 }}>
      <button onClick={listening ? stop : start}>
        {listening ? "⏹ Stop" : "🎙 Start listening"}
      </button>
      {listening && <p>🔴 Listening...</p>}
      {vibe && (
        <p>
          Vibe: valence {vibe.valence}, energy {vibe.energy} ({vibe.mood_tags.join(", ")})
        </p>
      )}
      {nowPlaying && <p>🎵 {nowPlaying.title} by {nowPlaying.artist}</p>}
    </div>
  );
}