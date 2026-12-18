import { useCallback, useEffect, useRef, useState } from "react";

const FADE_MS = 2500;
const PREFETCH_S = 20; // ask for the next song this long before the current one ends

/**
 * Two audio decks that crossfade. When a song is about to end and nothing is queued,
 * it calls onNeedNext(), which should fetch a song and pass it to queue().
 */
export function usePlayer({ onNeedNext, onSkip }) {
  const decks = useRef(null);
  const idx = useRef(0);
  const fading = useRef(false);
  const queued = useRef(null);
  const asked = useRef(false);
  const active = useRef(false);
  const recent = useRef([]);
  const handlers = useRef({ onNeedNext, onSkip });
  const [current, setCurrent] = useState(null);
  const [upNext, setUpNext] = useState(null);
  const [progress, setProgress] = useState(0);
  const [muted, setMuted] = useState(false);

  useEffect(() => {
    handlers.current = { onNeedNext, onSkip };
  }, [onNeedNext, onSkip]);

  const play = useCallback((song) => {
    const [a, b] = [decks.current[idx.current], decks.current[1 - idx.current]];
    active.current = true;
    fading.current = true;
    queued.current = null;
    asked.current = false;
    setUpNext(null);
    recent.current = [...recent.current, song.id, song.title].slice(-30);
    setCurrent(song);
    setProgress(0);
    b.src = song.url;
    b.volume = 0;
    b.play().catch((e) => console.warn("play failed", e));
    const steps = 25;
    let n = 0;
    const t = setInterval(() => {
      n++;
      b.volume = Math.min(n / steps, 1);
      a.volume = Math.max(1 - n / steps, 0);
      if (n >= steps) {
        clearInterval(t);
        a.pause();
        idx.current = 1 - idx.current;
        fading.current = false;
      }
    }, FADE_MS / steps);

    if ("mediaSession" in navigator) {
      navigator.mediaSession.metadata = new MediaMetadata({
        title: song.title,
        artist: song.artist,
        album: "Mehfil",
        artwork: song.image ? [{ src: song.image, sizes: "480x480" }] : [],
      });
    }
  }, []);

  const queue = useCallback(
    (song) => {
      if (!song || !active.current) return;
      const deck = decks.current[idx.current];
      // nothing audible right now (song ended or failed to load): play straight away
      if (!fading.current && (deck.ended || deck.error || deck.paused)) play(song);
      else {
        queued.current = song;
        setUpNext(song);
      }
    },
    [play],
  );

  const stop = useCallback(() => {
    active.current = false;
    decks.current.forEach((d) => d.pause());
    queued.current = null;
    asked.current = false;
    setCurrent(null);
    setUpNext(null);
    setProgress(0);
  }, []);

  useEffect(() => {
    const ds = [new Audio(), new Audio()];
    decks.current = ds;
    const askForNext = () => {
      if (asked.current || queued.current || !active.current) return;
      asked.current = true;
      handlers.current.onNeedNext?.();
    };
    ds.forEach((d, i) => {
      d.preload = "auto";
      d.ontimeupdate = () => {
        if (i !== idx.current || !d.duration) return;
        setProgress(d.currentTime / d.duration);
        const left = d.duration - d.currentTime;
        if (left < PREFETCH_S) askForNext();
        if (!fading.current && queued.current && left < FADE_MS / 1000 + 0.5) play(queued.current);
      };
      d.onended = () => {
        if (i !== idx.current || fading.current) return;
        if (queued.current) play(queued.current);
        else askForNext();
      };
      d.onerror = () => {
        if (i !== idx.current || !active.current) return;
        console.warn("stream failed, finding another song");
        asked.current = false;
        askForNext();
      };
    });

    if ("mediaSession" in navigator) {
      navigator.mediaSession.setActionHandler("nexttrack", () => handlers.current.onSkip?.());
    }
    return () => ds.forEach((d) => d.pause());
  }, [play]);

  useEffect(() => {
    decks.current?.forEach((d) => (d.muted = muted));
  }, [muted]);

  return {
    current,
    upNext,
    progress,
    muted,
    setMuted,
    play,
    queue,
    stop,
    isFading: () => fading.current,
    isPlaying: () => active.current && !!current,
    recentIds: () => recent.current,
  };
}
