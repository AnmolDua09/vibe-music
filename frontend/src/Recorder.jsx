import { useEffect, useRef, useState } from "react";

const WINDOW_MS = 15000;
const FADE_MS = 2500;
const SHIFT_THRESHOLD = 0.5; // valence + energy change that forces an immediate switch
const API = "http://localhost:8000";

export default function Recorder() {
  const [listening, setListening] = useState(false);
  const [vibe, setVibe] = useState(null);
  const [nowPlaying, setNowPlaying] = useState(null);
  const [library, setLibrary] = useState([]);
  const [progress, setProgress] = useState(0);
  const [muted, setMuted] = useState(false);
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
      d.ontimeupdate = () => {
        if (i !== deckIdx.current) return;
        if (d.duration) setProgress(d.currentTime / d.duration);
        if (fadingRef.current || !nextSongRef.current) return;
        // start the next song while the current one is ending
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

  useEffect(() => {
    decksRef.current.forEach((d) => (d.muted = muted));
  }, [muted]);

  useEffect(() => {
    fetch(`${API}/songs`)
      .then((r) => r.json())
      .then(setLibrary)
      .catch(() => {});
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
    setVibe(null);
    setNowPlaying(null);
    setProgress(0);
  };

  const hue = vibe ? 235 + 165 * vibe.valence : 235; // blue -> magenta -> amber
  const energy = vibe ? vibe.energy : 0.3;
  const moodText = vibe
    ? vibe.mood_tags.join(", ")
    : listening
      ? "Listening"
      : "Waiting for the room";

  return (
    <main
      className="app"
      style={{ "--hue": hue, "--pulse": `${(5 - 3.6 * energy).toFixed(2)}s` }}
    >
      <header className="top">
        <span className="brand">Vibe Music</span>
        <button className="chip" onClick={() => setMuted((m) => !m)} aria-pressed={muted}>
          {muted ? "Unmute" : "Mute"}
        </button>
      </header>

      <section className="stage">
        <div
          className="field"
          role="img"
          aria-label={vibe ? `Current mood: ${vibe.mood_tags.join(", ")}` : "Mood map, no reading yet"}
        >
          {library.map((s) => (
            <i
              key={s.id}
              title={`${s.title} by ${s.artist}`}
              className={`dot${nowPlaying?.id === s.id ? " on" : ""}`}
              style={{ left: `${s.energy * 100}%`, top: `${(1 - s.valence) * 100}%` }}
            />
          ))}
          {vibe && (
            <div
              className="orb"
              style={{ left: `${vibe.energy * 100}%`, top: `${(1 - vibe.valence) * 100}%` }}
            />
          )}
          <span className="axis n">Bright mood</span>
          <span className="axis s">Low mood</span>
          <span className="axis w">Calm</span>
          <span className="axis e">Intense</span>
        </div>

        <div className="reading">
          <p className="mood">{moodText}</p>
          <p className="hint">
            {listening
              ? `The mood updates every ${WINDOW_MS / 1000} seconds. Recordings are deleted right away.`
              : "Start listening and talk normally. The music follows the room."}
          </p>
          <button className="listen" onClick={listening ? stop : start} aria-pressed={listening}>
            <span className="ring"><span className="core" /></span>
            {listening ? "Stop listening" : "Start listening"}
          </button>
        </div>
      </section>

      <footer className="player">
        {nowPlaying ? (
          <>
            <div>
              <p className="title">{nowPlaying.title}</p>
              <p className="meta">{nowPlaying.artist}</p>
            </div>
            {nowPlaying.license && (
              <a className="meta" href={nowPlaying.license} target="_blank" rel="noreferrer">
                Creative Commons license
              </a>
            )}
          </>
        ) : (
          <p className="meta">Nothing playing yet</p>
        )}
        <div className="bar"><i style={{ width: `${progress * 100}%` }} /></div>
      </footer>
    </main>
  );
}
