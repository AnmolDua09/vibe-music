import { useCallback, useEffect, useRef, useState } from "react";
import { usePlayer } from "./usePlayer";
import { useListener } from "./useListener";

const API = "/api";
const SHIFT_THRESHOLD = 0.5; // valence + energy change that switches the song right away
const MUSIC_OPTIONS = [
  { id: "auto", label: "Auto", hint: "Follows the language you speak" },
  { id: "hindi", label: "हिंदी", hint: "Hindi and Indian music" },
  { id: "english", label: "English", hint: "Global catalog" },
  { id: "both", label: "Both", hint: "A mix of everything" },
];
const LANG_LABEL = { en: "English", hi: "हिंदी", mixed: "Hinglish" };

/** A sensible first song before anyone has said anything. */
function starterVibe() {
  const h = new Date().getHours();
  if (h >= 6 && h < 12) return { valence: 0.7, energy: 0.45, mood_tags: ["uplifting"] };
  if (h >= 12 && h < 18) return { valence: 0.65, energy: 0.55, mood_tags: ["happy"] };
  if (h >= 18 && h < 23) return { valence: 0.6, energy: 0.4, mood_tags: ["relaxing"] };
  return { valence: 0.5, energy: 0.25, mood_tags: ["calm"] };
}

async function post(path, body) {
  const res = await fetch(`${API}${path}`, {
    method: "POST",
    ...(body instanceof FormData
      ? { body }
      : { body: JSON.stringify(body), headers: { "Content-Type": "application/json" } }),
  });
  if (!res.ok) throw new Error(`${path} ${res.status}`);
  return res.json();
}

export default function App() {
  const [music, setMusic] = useState(() => localStorage.getItem("mehfil.music") || "auto");
  const [vibe, setVibe] = useState(null);
  const [heard, setHeard] = useState(null);
  const [trail, setTrail] = useState([]);
  const [busy, setBusy] = useState(false);
  const [offline, setOffline] = useState(false);
  const levelRef = useRef(null);
  const vibeRef = useRef(null);
  const langRef = useRef(null);
  const musicRef = useRef(music);
  const playerRef = useRef(null);

  useEffect(() => {
    musicRef.current = music;
    localStorage.setItem("mehfil.music", music);
  }, [music]);

  const fetchNext = useCallback(async () => {
    const v = vibeRef.current || starterVibe();
    try {
      const { song } = await post("/next", {
        ...v,
        music: musicRef.current,
        lang: langRef.current,
        exclude: playerRef.current.recentIds(),
      });
      setOffline(false);
      return song;
    } catch {
      setOffline(true);
      return null;
    }
  }, []);

  const skip = useCallback(async () => {
    const song = await fetchNext();
    if (song) playerRef.current.play(song);
  }, [fetchNext]);

  const player = usePlayer({
    onNeedNext: useCallback(async () => playerRef.current.queue(await fetchNext()), [fetchNext]),
    onSkip: skip,
  });
  useEffect(() => {
    playerRef.current = player;
  });

  const onClip = useCallback(async (blob) => {
    const fd = new FormData();
    fd.append("audio", blob, "clip.webm");
    fd.append("exclude", playerRef.current.recentIds().join(","));
    fd.append("music", musicRef.current);
    let data;
    try {
      setBusy(true);
      data = await post("/analyze", fd);
      setOffline(false);
    } catch {
      setOffline(true);
      return;
    } finally {
      setBusy(false);
    }
    if (data.transcript) setHeard({ text: data.transcript, lang: data.lang });
    if (data.lang) langRef.current = data.lang;
    if (!data.song || !data.vibe) return; // silence or a failed read: keep the music as it is

    const prev = vibeRef.current;
    vibeRef.current = data.vibe;
    setVibe(data.vibe);
    setTrail((t) => [...t, data.vibe].slice(-10));
    const shift = prev
      ? Math.abs(prev.valence - data.vibe.valence) + Math.abs(prev.energy - data.vibe.energy)
      : Infinity;
    const p = playerRef.current;
    if (!p.isPlaying() || (shift > SHIFT_THRESHOLD && !p.isFading())) p.play(data.song);
    else p.queue(data.song); // same mood: let the current song finish
  }, []);

  const listener = useListener({ onClip, levelRef });

  const start = useCallback(async () => {
    const ok = await listener.start();
    if (!ok) return;
    const song = await fetchNext(); // music starts now, not after the first read
    if (song) playerRef.current.play(song);
  }, [listener, fetchNext]);

  const stop = useCallback(() => {
    listener.stop();
    playerRef.current.stop();
    vibeRef.current = null;
    langRef.current = null;
    setVibe(null);
    setHeard(null);
    setTrail([]);
  }, [listener]);

  const live = listener.listening;
  useEffect(() => {
    const onKey = (e) => {
      if (e.target.closest("button, input, a")) return;
      if (e.code === "Space") {
        e.preventDefault();
        live ? stop() : start();
      } else if (live && (e.key === "ArrowRight" || e.key === "n")) skip();
      else if (e.key === "m") playerRef.current.setMuted((m) => !m);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [live, start, stop, skip]);

  const hue = vibe ? 250 + 150 * vibe.valence : 285; // indigo -> rani pink -> marigold
  const energy = vibe ? vibe.energy : 0.35;
  const song = player.current;

  return (
    <main
      className={`app${live ? " live" : ""}`}
      style={{ "--hue": hue, "--pulse": `${(5 - 3.4 * energy).toFixed(2)}s` }}
    >
      <header className="top">
        <div className="brand">
          <span className="word">mehfil</span>
          <span className="deva" lang="hi">महफ़िल</span>
        </div>
        <div className="seg" role="radiogroup" aria-label="Music language">
          {MUSIC_OPTIONS.map((o) => (
            <button
              key={o.id}
              role="radio"
              aria-checked={music === o.id}
              title={o.hint}
              aria-label={`${o.id === "hindi" ? "Hindi" : o.label} music`}
              lang={o.id === "hindi" ? "hi" : undefined}
              onClick={() => setMusic(o.id)}
            >
              {o.label}
            </button>
          ))}
        </div>
      </header>

      <section className="stage">
        <div className="orb-wrap" ref={levelRef}>
          <div className="orb" />
          <div className="halo" />
        </div>

        <div className="reading" aria-live="polite">
          {!live && (
            <>
              <h1 className="caption">Music that reads the room.</h1>
              <p className="sub">
                Talk in Hindi, English or both. Mehfil listens, feels the mood, and plays a song
                to match. Music starts the moment you tap.
              </p>
            </>
          )}
          {live && (
            <>
              <h1 className="caption">
                {vibe?.caption || (vibe ? vibe.mood_tags.join(", ") : "Listening to the room…")}
              </h1>
              <div className="tags">
                {vibe?.mood_tags.map((t) => <span key={t}>{t}</span>)}
                {heard?.lang && <span className="lang">{LANG_LABEL[heard.lang]}</span>}
                {busy && <span className="reading-dot">reading the room</span>}
              </div>
              {heard?.text && (
                <p className="heard" lang={heard.lang === "en" ? "en" : "hi"}>
                  “{heard.text.length > 140 ? heard.text.slice(0, 140) + "…" : heard.text}”
                </p>
              )}
            </>
          )}
          {listener.error && <p className="error">{listener.error}</p>}
          {offline && <p className="error">Can't reach the Mehfil server. Is the backend running?</p>}

          <div className="controls">
            <button className="go" onClick={live ? stop : start} aria-pressed={live}>
              <span className="dot" />
              {live ? "End the mehfil" : "Start the mehfil"}
            </button>
            {live && (
              <button className="ghost" onClick={skip} title="Skip (→)">
                Skip
              </button>
            )}
          </div>
          <p className="keys">
            <kbd>Space</kbd> start / stop · <kbd>→</kbd> skip · <kbd>M</kbd> mute
          </p>
        </div>

        <figure className="map" aria-label="Mood over time">
          <svg viewBox="0 0 100 100" preserveAspectRatio="none">
            <line x1="50" y1="0" x2="50" y2="100" />
            <line x1="0" y1="50" x2="100" y2="50" />
            {trail.length > 1 && (
              <polyline
                points={trail.map((v) => `${v.energy * 100},${(1 - v.valence) * 100}`).join(" ")}
              />
            )}
          </svg>
          {trail.map((v, i) => (
            <i
              key={i}
              className={i === trail.length - 1 ? "now" : ""}
              style={{
                left: `${v.energy * 100}%`,
                top: `${(1 - v.valence) * 100}%`,
                opacity: 0.25 + (0.75 * (i + 1)) / trail.length,
              }}
            />
          ))}
          <span className="ax n">bright</span>
          <span className="ax s">low</span>
          <span className="ax w">calm</span>
          <span className="ax e">intense</span>
          <figcaption>Mood trail</figcaption>
        </figure>
      </section>

      <footer className={`player${song ? " on" : ""}`}>
        <div className="art" style={song?.image ? { backgroundImage: `url(${song.image})` } : {}} />
        <div className="info">
          {song ? (
            <>
              <p className="title">{song.title}</p>
              <p className="meta">
                {song.artist} · <span className="src">{song.source}</span>
                {song.license && (
                  <>
                    {" · "}
                    <a href={song.license} target="_blank" rel="noreferrer">CC license</a>
                  </>
                )}
              </p>
            </>
          ) : (
            <p className="meta">Nothing playing yet</p>
          )}
          {player.upNext && <p className="next">Up next · {player.upNext.title}</p>}
        </div>
        <button
          className="ghost small"
          onClick={() => player.setMuted((m) => !m)}
          aria-pressed={player.muted}
        >
          {player.muted ? "Unmute" : "Mute"}
        </button>
        <div className="bar">
          <i style={{ width: `${player.progress * 100}%` }} />
        </div>
      </footer>
    </main>
  );
}
