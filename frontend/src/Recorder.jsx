import { useRef, useState } from "react";

const WINDOW_MS = 15000;
const API = "http://localhost:8000";

export default function Recorder() {
  const [listening, setListening] = useState(false);
  const [vibe, setVibe] = useState(null);
  const [nowPlaying, setNowPlaying] = useState(null);
  const streamRef = useRef(null);
  const recRef = useRef(null);
  const activeRef = useRef(false);
  const audioRef = useRef(null);
  const nextSongRef = useRef(null);
  const recentRef = useRef([]);

  const play = (song) => {
    recentRef.current = [...recentRef.current, song.id].slice(-5);
    setNowPlaying(song);
    audioRef.current.src = `/songs/${song.file}`;
    audioRef.current.play().catch(console.error);
  };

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
    setVibe(data.vibe);
    if (data.song) {
      nextSongRef.current = data.song;
      if (audioRef.current.paused) play(data.song); // nothing playing yet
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
    audioRef.current.pause();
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
      <audio
        ref={audioRef}
        onEnded={() => nextSongRef.current && play(nextSongRef.current)}
      />
    </div>
  );
}