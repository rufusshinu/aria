// Voice conversations using the browser's speech services.
import { h, api, safely } from "./ui.js";

const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
export const canListen = Boolean(Recognition);
export const canSpeak = "speechSynthesis" in window;

let activeDictation = null;
export function stopDictation() {
  const rec = activeDictation;
  activeDictation = null;
  try { rec?.abort(); } catch { /* already stopped */ }
}

// Speech to text into an input box. onState gets "listening", "error" (with a code) or "idle".
export function dictate(input, settings, onState) {
  stopDictation();
  if (!canListen) { onState("error", "unsupported"); onState("idle"); return null; }
  const rec = new Recognition();
  rec.lang = settings.language || "en-IN";
  rec.interimResults = true;
  rec.continuous = false; // one phrase per tap: continuous mode repeats words on phones
  const base = input.value ? input.value.replace(/\s+$/, "") + " " : "";
  rec.onresult = (e) => {
    const heard = Array.from(e.results, (r) => r[0].transcript).join("");
    input.value = (base + heard).slice(0, 4000);
  };
  rec.onerror = (e) => onState("error", e.error);
  rec.onend = () => { if (activeDictation === rec) activeDictation = null; onState("idle"); };
  try {
    rec.start();
  } catch {
    onState("error", "start-failed");
    onState("idle");
    return null;
  }
  activeDictation = rec;
  onState("listening");
  return rec;
}

export function speak(text, settings, onend) {
  if (!canSpeak) return onend?.();
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text.replace(/[•“”]/g, ""));
  u.rate = settings.rate || 1;
  u.lang = settings.language || "en-IN";
  const voice = speechSynthesis.getVoices().find((v) => v.name === settings.voice);
  if (voice) u.voice = voice;
  u.onend = u.onerror = () => onend?.();
  speechSynthesis.speak(u);
}

export function openVoice(state, renderActions, onClose) {
  stopDictation();
  let recognition = null, stream = null, audio = null, frame = 0, closed = false, mode = "idle", conversationId = null;
  const status = h("h2", { "data-testid": "voice-state" }, "Ready");
  const said = h("div", { class: "said muted" }, "Tap the orb and speak.");
  const actionBox = h("div", {});
  const canvas = h("canvas", { width: 480, height: 90, "aria-hidden": "true" });
  const hands = h("input", { type: "checkbox" });
  const orb = h("button", { class: "orb", "aria-label": "Start or interrupt", onclick: () => (mode === "listening" ? stopListening() : listen()) }, "🎙");
  const overlay = h("div", { class: "overlay", role: "dialog", "aria-label": "Voice conversation" },
    h("div", { class: "card voice" }, status, canvas, orb, said, actionBox,
      h("div", { class: "row spread" },
        h("label", { class: "row small" }, hands, "Keep listening after replies"),
        h("button", { onclick: close }, "Close")),
      h("p", { class: "muted small" }, canListen
        ? "Speech recognition is provided by your browser and may send audio to its maker (for example Google in Chrome)."
        : "This browser has no speech recognition. Use Chrome, Edge or Safari, or type in Chat.")));
  document.body.append(overlay);
  orb.disabled = !canListen;

  const setMode = (m, label) => { mode = m; status.textContent = label; };

  async function waveform() {
    try {
      const turn = recognition;
      const media = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (closed || mode !== "listening" || turn !== recognition) return media.getTracks().forEach((t) => t.stop());
      stopWaveform();
      stream = media;
      audio = new AudioContext();
      const analyser = audio.createAnalyser();
      analyser.fftSize = 512;
      audio.createMediaStreamSource(stream).connect(analyser);
      const data = new Uint8Array(analyser.fftSize), g = canvas.getContext("2d");
      cancelAnimationFrame(frame);
      (function draw() {
        analyser.getByteTimeDomainData(data);
        g.clearRect(0, 0, canvas.width, canvas.height);
        g.strokeStyle = "#8b6cff"; g.lineWidth = 2; g.beginPath();
        data.forEach((v, i) => g.lineTo((i / data.length) * canvas.width, (v / 255) * canvas.height));
        g.stroke();
        frame = requestAnimationFrame(draw);
      })();
    } catch { /* the waveform is optional; recognition reports permission errors itself */ }
  }

  // Release the mic after each turn; a held stream stops some phones from hearing the next one.
  function stopWaveform() {
    cancelAnimationFrame(frame);
    stream?.getTracks().forEach((t) => t.stop());
    stream = null;
    audio?.close();
    audio = null;
  }

  function stopListening() { recognition?.stop(); }

  // Silence an old recognizer so its late "aborted"/"end" events can't reset the new one.
  function dropRecognition() {
    if (!recognition) return;
    recognition.onresult = recognition.onerror = recognition.onend = null;
    recognition.abort();
    recognition = null;
  }

  function listen() {
    if (!canListen || closed) return;
    speechSynthesis?.cancel(); // interrupt ARIA
    dropRecognition();
    stopWaveform();
    recognition = new Recognition();
    recognition.lang = state.user.settings.language;
    recognition.interimResults = true;
    let heard = "";
    recognition.onresult = (e) => {
      heard = Array.from(e.results, (r) => r[0].transcript).join("");
      said.textContent = heard;
    };
    recognition.onerror = (e) => {
      heard = "";
      setMode("idle", "Ready");
      said.textContent = e.error === "not-allowed" ? "Microphone permission was denied. Allow it in your browser's site settings."
        : e.error === "no-speech" ? "I didn't hear anything." : `Voice error: ${e.error}`;
    };
    recognition.onend = () => {
      stopWaveform();
      if (heard.trim()) send(heard.trim());
      else if (mode === "listening") setMode("idle", "Ready");
    };
    setMode("listening", "Listening…");
    actionBox.replaceChildren();
    recognition.start();
    waveform();
  }

  async function send(text) {
    setMode("thinking", "Thinking…");
    await safely(async () => {
      const res = await api("/chat", "POST", { message: text, conversation_id: conversationId });
      conversationId = res.conversation_id;
      if (closed) return;
      said.textContent = `You: ${text}\n\nARIA: ${res.message.content}`;
      actionBox.replaceChildren(...renderActions(res.message.actions));
      setMode("speaking", "Speaking — tap the orb to interrupt");
      speak(res.message.content, state.user.settings, () => {
        if (mode !== "speaking" || closed) return;
        setMode("idle", "Ready");
        if (hands.checked) listen();
      });
    });
    if (mode === "thinking") setMode("idle", "Ready");
  }

  function close() {
    closed = true;
    dropRecognition();
    speechSynthesis?.cancel();
    stopWaveform();
    overlay.remove();
    onClose();
  }
}
