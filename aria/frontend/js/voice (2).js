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
  rec.continuous = true;
  const base = input.value ? input.value.replace(/\s+$/, "") + " " : "";
  let finalText = "";
  rec.onresult = (e) => {
    let interim = "";
    for (let i = e.resultIndex || 0; i < e.results.length; i++) {
      const piece = e.results[i][0].transcript;
      if (e.results[i].isFinal) finalText += piece; else interim += piece;
    }
    input.value = (base + finalText + interim).slice(0, 4000);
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
  // Some browsers (notably Chrome) sometimes never fire "end", so also watch for silence.
  let done = false, quiet = 0;
  const finish = () => {
    if (done) return;
    done = true;
    clearInterval(watch);
    clearTimeout(limit);
    onend?.();
  };
  const watch = setInterval(() => {
    quiet = speechSynthesis.speaking || speechSynthesis.pending ? 0 : quiet + 1;
    if (quiet >= 3) finish();
  }, 500);
  // Last resort if the browser stays stuck on "speaking".
  const limit = setTimeout(() => { finish(); speechSynthesis.cancel(); }, 5000 + (u.text?.length ?? text.length) * 120 / u.rate);
  u.onend = u.onerror = finish;
  speechSynthesis.speak(u);
}

export function openVoice(state, renderActions, onClose) {
  stopDictation();
  let recognition = null, restart = 0, closed = false, mode = "idle";
  const status = h("h2", { "data-testid": "voice-state" }, "Ready");
  const said = h("div", { class: "said muted" }, "Tap the orb and speak.");
  const actionBox = h("div", {});
  const hands = h("input", { type: "checkbox" });
  hands.checked = true; // keep the conversation going by default
  const orb = h("button", { class: "orb", "aria-label": "Start or interrupt", onclick: () => (mode === "listening" ? stopListening() : listen()) }, "🎙");
  const overlay = h("div", { class: "overlay", role: "dialog", "aria-label": "Voice conversation" },
    h("div", { class: "card voice" }, status, orb, said, actionBox,
      h("div", { class: "row spread" },
        h("label", { class: "row small" }, hands, "Keep listening after replies"),
        h("button", { onclick: close }, "Close")),
      h("p", { class: "muted small" }, canListen
        ? "Speech recognition is provided by your browser and may send audio to its maker (for example Google in Chrome)."
        : "This browser has no speech recognition. Use Chrome, Edge or Safari, or type in Chat.")));
  document.body.append(overlay);
  orb.disabled = !canListen;

  const setMode = (m, label) => { mode = m; status.textContent = label; };

  function stopListening() { recognition?.stop(); }

  function listen() {
    if (!canListen || closed) return;
    speechSynthesis?.cancel(); // interrupt ARIA
    if (recognition) {
      // Detach the old session so its late events can't disturb the new one.
      recognition.onresult = recognition.onerror = recognition.onend = null;
      recognition.abort();
    }
    clearTimeout(restart);
    recognition = new Recognition();
    recognition.lang = state.user.settings.language;
    recognition.interimResults = true;
    let finalText = "", heard = "";
    recognition.onresult = (e) => {
      let text = "";
      for (const r of e.results) text += r[0].transcript;
      said.textContent = heard = text;
      if (e.results[e.results.length - 1].isFinal) finalText = text;
    };
    recognition.onerror = (e) => {
      heard = "";
      setMode("idle", "Ready");
      said.textContent = e.error === "not-allowed" ? "Microphone permission was denied. Allow it in your browser's site settings."
        : e.error === "no-speech" ? "I didn't hear anything." : `Voice error: ${e.error}`;
    };
    recognition.onend = () => {
      // Some browsers end without marking the words final, so send what was heard.
      const text = finalText || heard;
      if (text && mode === "listening") send(text);
      else if (mode === "listening") setMode("idle", "Ready");
    };
    setMode("listening", "Listening…");
    actionBox.replaceChildren();
    try {
      recognition.start();
    } catch {
      setMode("idle", "Ready");
      said.textContent = "Couldn't start the microphone. Tap the orb to try again.";
      return;
    }
  }

  async function send(text) {
    setMode("thinking", "Thinking…");
    await safely(async () => {
      // Voice and typing share one conversation, so the chat page shows everything that was said.
      const res = await api("/chat", "POST", { message: text, conversation_id: state.conversation, via: "voice" });
      state.conversation = res.conversation_id;
      if (closed) return;
      said.textContent = `You: ${text}\n\nARIA: ${res.message.content}`;
      actionBox.replaceChildren(...renderActions(res.message.actions));
      setMode("speaking", "Speaking — tap the orb to interrupt");
      speak(res.message.content, state.user.settings, () => {
        if (mode !== "speaking" || closed) return;
        setMode("idle", "Ready");
        // A short pause lets the speaker finish before the mic opens again.
        if (hands.checked) restart = setTimeout(listen, 400);
      });
    });
    if (mode === "thinking") setMode("idle", "Ready");
  }

  function close() {
    closed = true;
    recognition?.abort();
    speechSynthesis?.cancel();
    clearTimeout(restart);
    overlay.remove();
    onClose();
  }
}
