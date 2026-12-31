import { h, api, toast, safely, form } from "./ui.js";
import { ROUTES, actionCards } from "./views.js";
import { openVoice, speak, stopDictation } from "./voice.js";

const root = document.getElementById("root");
const state = { user: null, conversation: null, day: null };
let renderId = 0, poll = null;
const alerted = new Set();
const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;

state.applyTheme = () => (document.documentElement.dataset.theme = state.user?.settings.theme || "dark");
state.voice = () => openVoice(state, (list) => actionCards(list), () => safely(render));

function authScreen(registering = false) {
  clearInterval(poll);
  root.replaceChildren(h("div", { class: "center" }, h("div", { class: "card auth" },
    h("div", { class: "brand" }, "ARIA"), h("p", { class: "muted" }, "One AI. Your Entire Life. In Sync."),
    h("h2", {}, registering ? "Create your account" : "Welcome back"),
    form([
      ...(registering ? [{ name: "name", label: "Your name", required: true, autocomplete: "name" }] : []),
      { name: "email", label: "Email", type: "email", required: true, autocomplete: "email" },
      { name: "password", label: registering ? "Password (8+ characters)" : "Password", type: "password", required: true,
        minlength: registering ? 8 : undefined, autocomplete: registering ? "new-password" : "current-password" },
    ], registering ? "Create account" : "Sign in", async (v) => {
      const res = await api(registering ? "/auth/register" : "/auth/login", "POST", { ...v, timezone });
      state.user = res.user;
      location.hash = res.user.onboarded ? "home" : "onboarding";
      start();
    }),
    h("button", { class: "ghost", onclick: () => authScreen(!registering) }, registering ? "I already have an account" : "Create an account"))));
}

async function onboarding() {
  const questions = await api("/onboarding/questions");
  const answers = {};
  let i = 0;
  const box = h("div", { class: "card auth" });
  const finish = () => { location.hash = "home"; };
  const review = async () => {
    const { facts } = await api("/onboarding/preview", "POST", { answers });
    const checks = facts.map((f) => h("input", { type: "checkbox", checked: !f.sensitive }));
    box.replaceChildren(h("h2", {}, "Here's what I understood"),
      h("p", { class: "muted small" }, "Only ticked items are saved. Sensitive ones start unticked. You can edit them later in Profile."),
      ...facts.map((f, n) => h("label", { class: "item" }, checks[n], h("span", { class: "grow" }, f.content), f.sensitive && h("span", { class: "tag warn" }, "sensitive"))),
      h("button", { class: "primary", onclick: () => safely(async () => {
        const chosen = facts.filter((_, n) => checks[n].checked).map(({ content, category, key }) => ({ content, category, key }));
        const res = await api("/onboarding/confirm", "POST", { facts: chosen });
        res.skipped.forEach((s) => toast(s));
        state.user = await api("/me");
        finish();
      }) }, "Save and open ARIA"));
  };
  const step = () => {
    const q = questions[i];
    const text = h("textarea", { rows: 4, maxlength: 2000, "aria-label": q.text, placeholder: "Example: " + q.example });
    text.value = answers[q.id] || "";
    const next = (skip) => safely(async () => {
      answers[q.id] = skip ? "" : text.value;
      if (++i < questions.length) step(); else await review();
    });
    box.replaceChildren(h("p", { class: "muted small" }, `Question ${i + 1} of ${questions.length}`), h("h2", {}, q.text), text,
      h("div", { class: "row spread" },
        h("div", { class: "row" }, i > 0 && h("button", { onclick: () => { answers[q.id] = text.value; i--; step(); } }, "Back"),
          h("button", { class: "ghost", onclick: finish }, "Skip setup")),
        h("div", { class: "row" }, h("button", { onclick: () => next(true) }, "Skip"), h("button", { class: "primary", onclick: () => next(false) }, "Next"))));
    text.focus();
  };
  step();
  root.replaceChildren(h("div", { class: "center" }, box));
}

async function render() {
  if (!state.user) return;
  stopDictation();
  const route = location.hash.slice(1) || "home";
  if (route === "onboarding") return onboarding();
  const id = ++renderId;
  const key = ROUTES[route] ? route : "home";
  const content = await ROUTES[key][2](state, () => safely(render));
  if (id !== renderId) return; // a newer navigation won
  root.replaceChildren(h("div", { class: "shell" },
    h("nav", { "aria-label": "Main" }, h("div", { class: "brand" }, "ARIA"),
      Object.entries(ROUTES).map(([k, [icon, label]]) => h("a", { href: "#" + k, class: k === key ? "on" : "", "aria-current": k === key ? "page" : null }, h("span", { "aria-hidden": "true" }, icon), label))),
    h("main", {}, ...content.filter(Boolean))),
    ...(key === "home" ? [] : [h("button", { class: "orb fab", "aria-label": "Talk to ARIA", onclick: state.voice }, "🎙")]));
}

async function checkReminders() {
  for (const r of await api("/reminders/due")) {
    const tag = `${r.id}:${r.due_at}`;
    if (alerted.has(tag)) continue;
    alerted.add(tag);
    toast(`⏰ ${r.text}`, { sticky: true, actions: [
      ["Done", async () => { await api(`/reminders/${r.id}/dismiss`, "POST"); await render(); }],
      ["Snooze 10 min", async () => { await api(`/reminders/${r.id}/snooze`, "POST"); await render(); }],
    ] });
    if (window.Notification?.permission === "granted") {
      try { new Notification("ARIA reminder", { body: r.text, tag }); } catch { /* some mobile browsers only allow service-worker notifications */ }
    }
    if (state.user.settings.speak_replies) speak(`Reminder: ${r.text}`, state.user.settings);
  }
}

function start() {
  state.applyTheme();
  clearInterval(poll);
  const tick = () => checkReminders().catch((e) => e.status === 401 && location.reload());
  poll = setInterval(tick, 15000);
  tick();
  safely(render);
}

window.addEventListener("hashchange", () => safely(render));
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});

try {
  state.user = await api("/me");
  start();
} catch (e) {
  if (e.status === 401) authScreen(false); // returning users get "Sign in", not "Create account"
  else root.textContent = "ARIA's server can't be reached. Start it and reload this page.";
}
