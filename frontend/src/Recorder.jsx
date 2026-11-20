import { useRef, useState } from "react";

const WINDOW_MS = 30000; // 30s per window

export default function Recorder() {
  const [listening, setListening] = useState(false);
  const [clips, setClips] = useState([]);
  const streamRef = useRef(null);
  const recRef = useRef(null);
  const activeRef = useRef(false);

  // New MediaRecorder per window so every blob is a complete, playable file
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
    const res = await fetch("http://localhost:8000/analyze", {
      method: "POST",
      body: fd,
    });
    console.log("backend:", await res.json());
  };

  const start = async () => {
    streamRef.current = await navigator.mediaDevices.getUserMedia({ audio: true });
    activeRef.current = true;
    setListening(true);
    while (activeRef.current) {
      const blob = await recordWindow();
      if (blob.size === 0) break;
      setClips((c) => [...c, URL.createObjectURL(blob)]);
      send(blob);
    }
  };

  const stop = () => {
    activeRef.current = false;
    setListening(false);
    recRef.current?.state !== "inactive" && recRef.current?.stop();
    streamRef.current?.getTracks().forEach((t) => t.stop());
  };

  return (
    <div style={{ padding: 24 }}>
      <button onClick={listening ? stop : start}>
        {listening ? "⏹ Stop" : "🎙 Start listening"}
      </button>
      {listening && <p>🔴 Listening...</p>}
      {clips.map((src, i) => (
        <audio key={i} src={src} controls style={{ display: "block", marginTop: 8 }} />
      ))}
    </div>
  );
}