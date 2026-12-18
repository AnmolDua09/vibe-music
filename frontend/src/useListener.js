import { useCallback, useRef, useState } from "react";

const FIRST_WINDOW_MS = 6000; // first read comes quickly
const WINDOW_MS = 10000;
const SPEECH_LEVEL = 0.025; // RMS above this counts as someone talking
const MIN_SPEECH_RATIO = 0.08; // skip windows that are mostly silence: no upload, no CPU

/**
 * Records the room in short windows. Quiet windows are dropped in the browser;
 * windows with speech go to onClip(blob). levelRef gets a live --level (0-1) CSS var.
 */
export function useListener({ onClip, onQuiet, levelRef }) {
  const [listening, setListening] = useState(false);
  const [error, setError] = useState(null);
  const run = useRef(null);

  const start = useCallback(async () => {
    setError(null);
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        // echo cancellation keeps our own music out of the recording
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
    } catch (e) {
      setError(
        e.name === "NotAllowedError"
          ? "Mehfil needs the microphone. Allow it in the address bar, then try again."
          : "No microphone found.",
      );
      return false;
    }

    const ctx = new AudioContext();
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 1024;
    ctx.createMediaStreamSource(stream).connect(analyser);
    const buf = new Float32Array(analyser.fftSize);
    const state = { stream, ctx, alive: true, rec: null, frames: 0, loud: 0 };
    run.current = state;
    setListening(true);

    let smooth = 0;
    const meter = () => {
      if (!state.alive) return;
      analyser.getFloatTimeDomainData(buf);
      let sum = 0;
      for (const x of buf) sum += x * x;
      const rms = Math.sqrt(sum / buf.length);
      state.frames++;
      if (rms > SPEECH_LEVEL) state.loud++;
      smooth = smooth * 0.8 + Math.min(rms * 8, 1) * 0.2;
      levelRef.current?.style.setProperty("--level", smooth.toFixed(3));
      requestAnimationFrame(meter);
    };
    meter();

    const recordWindow = (ms) =>
      new Promise((resolve) => {
        const rec = new MediaRecorder(stream);
        state.rec = rec;
        state.frames = 0;
        state.loud = 0;
        const chunks = [];
        rec.ondataavailable = (e) => chunks.push(e.data);
        rec.onstop = () =>
          resolve({
            blob: new Blob(chunks, { type: rec.mimeType }),
            speech: state.frames ? state.loud / state.frames : 0,
          });
        rec.start();
        setTimeout(() => rec.state !== "inactive" && rec.stop(), ms);
      });

    (async () => {
      let ms = FIRST_WINDOW_MS;
      while (state.alive) {
        const { blob, speech } = await recordWindow(ms);
        ms = WINDOW_MS;
        if (!state.alive || blob.size === 0) break;
        if (speech < MIN_SPEECH_RATIO) onQuiet?.();
        else onClip(blob);
      }
    })();
    return true;
  }, [onClip, onQuiet, levelRef]);

  const stop = useCallback(() => {
    const s = run.current;
    if (!s) return;
    s.alive = false;
    if (s.rec?.state !== "inactive") s.rec?.stop();
    s.stream.getTracks().forEach((t) => t.stop());
    s.ctx.close();
    levelRef.current?.style.setProperty("--level", "0");
    run.current = null;
    setListening(false);
  }, [levelRef]);

  return { listening, error, start, stop };
}
