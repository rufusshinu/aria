import { h, api, toast, safely, card, empty, form, fmtDate, fmtTime, today, ring, donut, bars, svg, PALETTE } from "./ui.js";
import { canListen, canSpeak, speak, dictate, stopDictation } from "./voice.js";

const PRIORITY = { 1: "High", 2: "Medium", 3: "Low" };
const head = (title, sub) => [h("h1", {}, title), sub && h("p", { class: "muted" }, sub)];
const del = (label, path, refresh) => h("button", { class: "ghost", "aria-label": `Delete ${label}`, onclick: () => safely(async () => {
  if (!confirm(`Delete “${label}”?`)) return;
  await api(path, "DELETE"); await refresh();
}) }, "✕");
const progressBar = (pct) => h("div", { class: "bar", role: "progressbar", "aria-valuenow": pct, "aria-valuemin": 0, "aria-valuemax": 100 }, h("i", { style: `width:${Math.min(100, pct)}%` }));
const chart = (days, values, unit) => bars(days, values, unit);
const wide = (title, ...body) => h("section", { class: "card span2" }, h("h2", {}, title), ...body);

// Four headline rings, shared by Home and My Progress.
function kpiCards(state, p) {
  const cur = state.user.settings.currency, money = (n) => cur + Math.round(n).toLocaleString();
  const kpi = (title, pct, text, sub, from, to) => h("section", { class: "card kpi" },
    ring({ pct, text, from, to, label: title, size: 88, stroke: 10 }), h("div", { class: "grow" }, h("div", { class: "muted small" }, title), h("div", { class: "kpi-sub" }, sub)));
  const doneHabits = p.habits.filter((x) => x.done_today).length;
  const avgGoal = p.goals.length ? Math.round(p.goals.reduce((a, g) => a + g.progress, 0) / p.goals.length) : 0;
  const used = p.budget ? Math.round((100 * p.spent) / p.budget) : 0;
  return [
    kpi("Task completion", p.completion_rate ?? 0, p.completion_rate === null ? "–" : p.completion_rate + "%", `${p.done_total} of ${p.total} tasks done`, "var(--violet)", "var(--blue)"),
    kpi("Habits today", p.habits.length ? (100 * doneHabits) / p.habits.length : 0, `${doneHabits}/${p.habits.length}`, p.habits.length ? "habits ticked off" : "No habits yet", "var(--good)", "var(--blue)"),
    kpi("Goal progress", avgGoal, p.goals.length ? avgGoal + "%" : "–", p.goals.length ? `average of ${p.goals.length} goal(s)` : "No goals yet", "var(--c6)", "var(--violet)"),
    kpi("Monthly budget", Math.min(100, used), p.budget ? used + "%" : "–", p.budget ? `${money(p.spent)} of ${money(p.budget)}` : "Set a budget in Finance", used > 80 ? "var(--warn)" : "var(--blue)", used > 100 ? "var(--bad)" : used > 80 ? "var(--bad)" : "var(--good)"),
  ];
}
const statusDonut = (p) => donut({ text: String(p.total), sub: "tasks", segments: [
  { label: "Done", value: p.done_total, color: "var(--good)" },
  { label: "Open", value: p.open - p.overdue, color: "var(--blue)" },
  { label: "Overdue", value: p.overdue, color: "var(--bad)" }] });

function taskRow(t, refresh) {
  const overdue = !t.done && t.due_date && t.due_date < today();
  return h("div", { class: "item" + (t.done ? " done" : "") },
    h("input", { type: "checkbox", checked: t.done, "aria-label": `Complete ${t.title}`,
      onchange: (e) => safely(async () => { await api(`/tasks/${t.id}`, "PATCH", { done: e.target.checked }); await refresh(); }) }),
    h("div", { class: "grow" }, t.title),
    t.priority === 1 && h("span", { class: "tag warn" }, "High"),
    t.due_date && h("span", { class: "tag" + (overdue ? " bad" : "") }, (overdue ? "Overdue " : "") + fmtDate(t.due_date)),
    del(t.title, `/tasks/${t.id}`, refresh));
}
const eventRow = (e, refresh) => h("div", { class: "item" },
  h("span", { class: "tag" }, `${e.start}–${e.end}`), h("div", { class: "grow" }, e.title),
  e.repeat !== "none" && h("span", { class: "tag" }, e.repeat), e.kind === "plan" && h("span", { class: "tag" }, "planned"),
  refresh && del(e.title, `/events/${e.id}`, refresh));

export function actionCards(list, after) {
  return list.map((a) => {
    const box = h("div", { class: "action" });
    const draw = (x) => {
      const go = (verb) => () => safely(async () => { draw(await api(`/actions/${x.id}/${verb}`, "POST")); after?.(); });
      box.replaceChildren(h("div", {}, x.summary), h("div", { class: "row" },
        h("span", { class: "tag" }, x.status),
        x.status === "pending" && h("button", { class: "primary", onclick: go("approve") }, "Approve"),
        x.status === "pending" && h("button", { onclick: go("reject") }, "Dismiss"),
        x.status === "executed" && h("button", { onclick: go("undo") }, "Undo")));
    };
    draw(a);
    return box;
  });
}

// ARIA's daily job: once a day it prepares today's timetable and waits for approval (or just does it at level 4).
async function dailyPlan(refresh) {
  try {
    const { action } = await api("/schedule/auto", "POST");
    return action ? [h("section", { class: "card span2 autoplan" }, h("h2", {}, "ARIA planned your day"), ...actionCards([action], refresh))] : [];
  } catch { return []; }
}

async function home(state, refresh) {
  const [d, auto] = await Promise.all([api("/dashboard"), dailyPlan(refresh)]);
  const now = new Date(), hour = now.getHours(), p = d.progress;
  const greeting = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
  const stat = (n, label) => h("div", { class: "card stat" }, h("b", {}, n), h("span", { class: "muted small" }, label));
  const quick = (label, route) => h("button", { onclick: () => (location.hash = route) }, label);
  return [
    h("section", { class: "card hero" },
      h("div", {}, h("h1", {}, `${greeting}, ${state.user.name}`),
        h("p", { class: "muted" }, now.toLocaleString(undefined, { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" })),
        h("p", {}, `${d.due_today} task(s) due today or overdue · ${d.events.length} item(s) on your timetable`),
        h("div", { class: "row" }, quick("Plan my day", "schedule"), quick("Add task", "tasks"), quick("Ask ARIA", "chat"), quick("Log expense", "finance"))),
      h("button", { class: "orb", "aria-label": "Talk to ARIA", onclick: state.voice }, "🎙")),
    ...auto,
    h("div", { class: "kpis" }, ...kpiCards(state, p)),
    h("div", { class: "grid" }, wide("Tasks completed, last 7 days", chart(p.days, p.completed, "Tasks completed")), card("Task status", statusDonut(p))),
    h("div", { class: "grid" },
      card("Upcoming tasks", d.tasks.length ? d.tasks.map((t) => taskRow(t, refresh)) : empty("No open tasks. Add one, or tell ARIA “add task …”.")),
      card("Today's schedule", d.events.length ? d.events.map((e) => eventRow(e)) : empty("Nothing scheduled. Try “Plan my day”.")),
      card("Reminders", d.reminders.length ? d.reminders.map((r) => h("div", { class: "item" }, h("div", { class: "grow" }, r.text), h("span", { class: "tag" }, `${fmtDate(r.due_at)} ${fmtTime(r.due_at)}`))) : empty("No upcoming reminders.")),
      card("Goal progress", p.goals.length ? p.goals.map((g) => h("div", { class: "item" }, ring({ pct: g.progress, size: 52, stroke: 6, label: g.title }), h("div", { class: "grow" }, g.title))) : empty("No goals yet. Add one under Progress."))),
  ];
}

// Removes Markdown symbols from replies. Code blocks are left exactly as written.
function clean(text) {
  return String(text).split("```").map((part, i) => i % 2
    ? part.replace(/^[\w+-]*\r?\n/, "")
    : part
      .replace(/^[ \t]*([-*_])([ \t]*\1){2,}[ \t]*$/gm, "")
      .replace(/^[ \t]*#{1,6}[ \t]+/gm, "")
      .replace(/\*\*([^*\n]+)\*\*/g, "$1")
      .replace(/(^|[\s(])\*([^*\s][^*\n]*?)\*(?=[\s).,!?:;]|$)/gm, "$1$2")
      .replace(/`([^`\n]+)`/g, "$1")
      .replace(/^[ \t]*[-*•][ \t]+/gm, "\n")
      .replace(/[ \t]+(--|—)[ \t]+/g, ", ")
  ).join("\n").replace(/\n{3,}/g, "\n\n").trim();
}

async function chat(state) {
  let replyTo = null, stopPlaying = null;
  const replyChip = h("div", { class: "row small" });
  const setReply = (text) => {
    replyTo = text ? text.replace(/\s+/g, " ").slice(0, 160) : null;
    replyChip.replaceChildren(...(replyTo ? [h("span", { class: "muted" }, `↩ Replying to: ${replyTo.slice(0, 60)}…`),
      h("button", { type: "button", class: "ghost small", onclick: () => setReply(null) }, "Cancel")] : []));
    if (replyTo) input.focus();
  };
  const stopAudio = () => { stopPlaying?.(); if (canSpeak) speechSynthesis.cancel(); };
  const playButton = (text) => {
    let playing = false;
    const reset = () => { playing = false; button.textContent = "🔊 Play"; if (stopPlaying === reset) stopPlaying = null; };
    const button = h("button", { type: "button", class: "ghost small play", onclick: () => {
      if (playing) { reset(); return speechSynthesis.cancel(); }
      stopPlaying?.();
      playing = true;
      stopPlaying = reset;
      button.textContent = "⏹ Stop";
      speak(text, state.user.settings, () => { if (stopPlaying === reset) reset(); });
    } }, "🔊 Play");
    return button;
  };
  const log = h("div", { class: "chat" });
  const input = h("input", { placeholder: "Message ARIA…", "aria-label": "Message ARIA", maxlength: 4000, autocomplete: "off" });
  const picker = h("select", { "aria-label": "Conversation" });
  const [status, conversations] = await Promise.all([api("/status"), api("/conversations")]);
  const bubble = (m) => {
    const text = m.role === "assistant" ? clean(m.content) : m.content;
    const el = h("div", { class: "msg " + m.role }, text);
    if (m.meta?.file) el.append(h("div", { class: "muted small" }, `📎 ${m.meta.file.name}`));
    if (m.role === "user" && m.meta?.via === "voice") el.append(h("span", { class: "tag voice" }, "voice"));
    if (m.role === "assistant") {
      el.append(...actionCards(m.actions || []));
      for (const l of m.meta?.learned || [])
        el.append(h("div", { class: "muted small" }, l.outcome === "needs_permission"
          ? "Not saved: that looks sensitive. You can allow this in Settings." : `Remembered: ${l.content}`));
      if (m.meta?.warning) el.append(h("div", { class: "banner" }, m.meta.warning));
      el.append(h("div", { class: "msg-actions" },
        canSpeak && playButton(text),
        h("button", { type: "button", class: "ghost small", onclick: () => safely(async () => { await navigator.clipboard.writeText(text); toast("Copied"); }) }, "📋 Copy"),
        h("button", { type: "button", class: "ghost small", onclick: () => setReply(text) }, "↩ Reply")));
    }
    return el;
  };
  const show = (m) => { log.append(bubble(m)); log.lastChild.scrollIntoView({ block: "end" }); };
  const load = async () => {
    stopAudio();
    setReply(null);
    log.replaceChildren();
    if (!state.conversation) return log.append(empty("Try: “organise my day” or “remind me to call mum tomorrow at 6pm”."));
    (await api(`/conversations/${state.conversation}`)).forEach(show);
  };
  const fill = (list) => {
    picker.replaceChildren(h("option", { value: "" }, "New conversation"), ...list.map((c) => h("option", { value: c.id }, c.title)));
    picker.value = state.conversation || "";
  };
  picker.onchange = () => { state.conversation = Number(picker.value) || null; safely(load); };
  fill(conversations);
  await load();
  const icon = (...paths) => svg("svg", { viewBox: "0 0 24 24", width: 20, height: 20, fill: "none", stroke: "currentColor", "stroke-width": 2,
    "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" }, ...paths);
  const MIC_ERRORS = {
    "not-allowed": "Microphone permission was denied. Click the icon at the left of the address bar and allow the microphone.",
    "service-not-allowed": "Microphone permission was denied. Click the icon at the left of the address bar and allow the microphone.",
    "no-speech": "I didn't hear anything. Check that the right microphone is selected and speak closer to it.",
    "audio-capture": "No microphone was found. Plug one in or choose another in Windows Sound settings.",
    network: "The browser's speech service couldn't be reached. Check your internet connection.",
    unsupported: "Dictation needs Chrome or Edge. This browser has no speech recognition.",
  };
  let dictating = null;
  const dictateBtn = h("button", { type: "button", class: "dictate", title: "Speak instead of typing", "aria-label": "Dictate a message", "aria-pressed": "false",
    onclick: () => {
      if (dictating) return dictating.stop();
      dictating = dictate(input, state.user.settings, (event, code) => {
        if (event === "listening") { dictateBtn.classList.add("rec"); dictateBtn.setAttribute("aria-pressed", "true"); }
        if (event === "error" && code !== "aborted") toast(MIC_ERRORS[code] || `Dictation error: ${code}`, { error: true });
        if (event === "idle") { dictating = null; dictateBtn.classList.remove("rec"); dictateBtn.setAttribute("aria-pressed", "false"); input.focus(); }
      });
    } },
    icon(svg("rect", { x: 9, y: 2, width: 6, height: 12, rx: 3 }), svg("path", { d: "M5 11a7 7 0 0 0 14 0M12 18v4" })));
  let attached = null;
  const chip = h("div", { class: "row small" });
  const filePicker = h("input", { type: "file", hidden: true, accept: ".pdf,.txt,.md,.csv,.json,.log,.py,.js,.ts,.html,.css,.java,.c,.cpp,.xml,.yaml,.yml" });
  const attach = (file) => {
    attached = file;
    chip.replaceChildren(...(file ? [h("span", {}, `📎 ${file.name}`), h("button", { type: "button", class: "ghost small", onclick: () => attach(null) }, "Remove")] : []));
    filePicker.value = "";
  };
  filePicker.onchange = () => {
    const file = filePicker.files[0];
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) { filePicker.value = ""; return toast("The file is too big. The limit is 5 MB.", { error: true }); }
    attach(file);
  };
  const toBase64 = (file) => new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(",")[1] || "");
    reader.onerror = () => reject(new Error("Couldn't open that file."));
    reader.readAsDataURL(file);
  });
  let busy = false;
  const send = (e) => {
    e.preventDefault();
    stopDictation();
    const file = attached;
    const typed = input.value.trim() || (file ? "Please read this file and summarise it." : "");
    if (!typed || busy) return;
    const quoted = replyTo;
    const text = (quoted ? `${typed}\n\n(Replying to: "${quoted}")` : typed).slice(0, 4000);
    busy = true;
    safely(async () => {
      if (!state.conversation) log.replaceChildren();
      input.value = "";
      attach(null);
      setReply(null);
      stopAudio();
      show({ role: "user", content: text, meta: file ? { file: { name: file.name } } : {} });
      const pending = log.lastChild;
      const typing = h("div", { class: "msg assistant typing", role: "status", "aria-label": "ARIA is typing" }, h("i"), h("i"), h("i"));
      log.append(typing);
      typing.scrollIntoView({ block: "end" });
      try {
        const upload = file ? { name: file.name, data: await toBase64(file) } : null;
        const res = await api("/chat", "POST", { message: text, conversation_id: state.conversation, file: upload });
        state.conversation = res.conversation_id;
        typing.remove();
        show(res.message);
        if (state.user.settings.speak_replies) log.lastChild.querySelector(".play")?.click();
        fill(await api("/conversations"));
      } catch (err) { pending.remove(); typing.remove(); input.value = typed; attach(file); setReply(quoted); throw err; }
    }).finally(() => (busy = false));
  };
  return [
    ...head("ARIA Chat", status.configured && status.consent ? `Using ${status.provider} (${status.model})` : "Offline mode: commands and memory only"),
    h("div", { class: "row" }, picker, h("button", { class: "ghost danger", onclick: () => safely(async () => {
      if (!state.conversation || !confirm("Delete this conversation?")) return;
      await api(`/conversations/${state.conversation}`, "DELETE");
      state.conversation = null; fill(await api("/conversations")); await load();
    }) }, "Delete conversation")),
    log,
    replyChip, chip, filePicker,
    h("form", { class: "composer", onsubmit: send },
      h("button", { type: "button", title: "Upload a file", "aria-label": "Upload a file", onclick: () => filePicker.click() },
        icon(svg("path", { d: "M12 5v14M5 12h14" }))),
      input, dictateBtn,
      h("button", { type: "button", title: "Talk with ARIA out loud", "aria-label": "Voice conversation", onclick: state.voice },
        icon(svg("path", { d: "M4 10v4M8 6v12M12 3v18M16 7v10M20 10v4" }))),
      h("button", { class: "primary send", type: "submit", title: "Send", "aria-label": "Send" },
        icon(svg("path", { d: "M12 19V5M5 12l7-7 7 7" })))),
  ];
}

async function schedule(state, refresh) {
  const day = state.day || today();
  const auto = day === today() ? await dailyPlan(refresh) : [];
  const { events } = await api(`/schedule?day=${day}`);
  const proposal = h("div", {});
  const picker = h("input", { type: "date", value: day, "aria-label": "Day", onchange: (e) => { state.day = e.target.value || null; refresh(); } });
  const organise = () => safely(async () => {
    const plan = await api(`/schedule/plan?day=${day}`, "POST");
    proposal.replaceChildren(card("Proposed plan — nothing is saved yet",
      plan.blocks.length ? plan.blocks.map((b) => h("div", { class: "item" }, h("span", { class: "tag" }, `${b.start}–${b.end}`), h("div", { class: "grow" }, b.title)))
        : empty("No unscheduled open tasks, or no free time left that day."),
      plan.unplaced.length > 0 && empty("Didn't fit: " + plan.unplaced.join(", ")),
      empty(plan.note),
      plan.blocks.length > 0 && h("button", { class: "primary", onclick: () => safely(async () => {
        await api("/schedule/apply", "POST", { date: day, blocks: plan.blocks }); toast("Plan added to your timetable"); await refresh();
      }) }, "Add to timetable")));
  });
  return [
    ...head("My Schedule", "Fixed events, repeating classes and planned work."),
    h("div", { class: "row" }, picker, h("button", { class: "primary", onclick: organise }, "Organise this day")),
    ...auto,
    proposal,
    h("div", { class: "grid" },
      card("Timetable", events.length ? events.map((e) => eventRow(e, refresh)) : empty("Nothing on this day.")),
      card("Add event", form([
        { name: "title", label: "Title", required: true, wide: true }, { name: "date", label: "Date", type: "date", value: day, required: true },
        { name: "start", label: "Start", type: "time", required: true }, { name: "end", label: "End", type: "time", required: true },
        { name: "repeat", label: "Repeats", options: [["none", "No"], ["daily", "Daily"], ["weekly", "Weekly"]] },
      ], "Add", async (v) => { await api("/events", "POST", v); await refresh(); }))),
  ];
}

async function tasks(state, refresh) {
  const [list, reminders, goals] = await Promise.all([api("/tasks"), api("/reminders"), api("/goals")]);
  const open = list.filter((t) => !t.done).sort((a, b) => (a.due_date || "9").localeCompare(b.due_date || "9") || a.priority - b.priority);
  const done = list.filter((t) => t.done).slice(-20).reverse();
  const pending = reminders.filter((r) => !r.done).sort((a, b) => a.due_at.localeCompare(b.due_at));
  return [
    ...head("Tasks & reminders"),
    h("div", { class: "grid" },
      card("Tasks",
        form([
          { name: "title", label: "New task", required: true, wide: true },
          { name: "priority", label: "Priority", options: Object.entries(PRIORITY), value: "2", number: true },
          { name: "due_date", label: "Due", type: "date" }, { name: "minutes", label: "Minutes", type: "number", value: 30, min: 5 },
          { name: "goal_id", label: "Goal", options: [["", "None"], ...goals.map((g) => [g.id, g.title])], number: true },
        ], "Add task", async (v) => { await api("/tasks", "POST", v); await refresh(); }),
        open.length ? open.map((t) => taskRow(t, refresh)) : empty("No open tasks."),
        done.length > 0 && h("details", {}, h("summary", { class: "muted" }, `Completed (${done.length})`), done.map((t) => taskRow(t, refresh)))),
      card("Reminders",
        form([
          { name: "text", label: "Remind me to", required: true, wide: true }, { name: "due_at", label: "When", type: "datetime-local", required: true },
          { name: "repeat", label: "Repeats", options: [["none", "No"], ["daily", "Daily"], ["weekly", "Weekly"]] },
        ], "Set", async (v) => { await api("/reminders", "POST", v); await refresh(); }),
        pending.length ? pending.map((r) => h("div", { class: "item" }, h("div", { class: "grow" }, r.text),
          r.repeat !== "none" && h("span", { class: "tag" }, r.repeat), h("span", { class: "tag" }, `${fmtDate(r.due_at)} ${fmtTime(r.due_at)}`),
          del(r.text, `/reminders/${r.id}`, refresh))) : empty("No reminders."),
        empty("Reminders pop up while ARIA is open in a tab or installed window."))),
  ];
}

async function progress(state, refresh) {
  const p = await api("/progress");
  return [
    ...head("My Progress", "Built only from what you've recorded."),
    h("a", { href: "/api/reports/weekly.pdf" }, h("button", {}, "Download weekly report (PDF)")),
    h("div", { class: "kpis" }, ...kpiCards(state, p)),
    p.suggestions.length > 0 && h("div", { class: "grid" }, card("Observations", p.suggestions.map((s) => h("p", {}, s)))),
    h("div", { class: "grid" },
      wide(`Tasks completed: ${p.done_week} in 7 days`, chart(p.days, p.completed, "Tasks completed")),
      card("Task status", statusDonut(p)),
      card("Goals",
        form([{ name: "title", label: "New goal", required: true, wide: true }, { name: "target_date", label: "Target", type: "date" }],
          "Add goal", async (v) => { await api("/goals", "POST", v); await refresh(); }),
        p.goals.length ? p.goals.map((g) => h("div", { class: "item" },
          h("div", { class: "grow" }, g.title, progressBar(g.progress), h("span", { class: "muted small" }, g.linked ? `From ${g.linked} linked task(s)` : "Set progress yourself")),
          !g.linked && h("input", { type: "number", min: 0, max: 100, value: g.progress, style: "width:76px", "aria-label": `Progress for ${g.title}`,
            onchange: (e) => safely(async () => { await api(`/goals/${g.id}`, "PATCH", { progress: Number(e.target.value) }); await refresh(); }) }),
          h("span", { class: "tag" }, g.progress + "%"), del(g.title, `/goals/${g.id}`, refresh))) : empty("No goals yet.")),
      card("Habits",
        form([{ name: "name", label: "New habit", required: true, wide: true }], "Add habit", async (v) => { await api("/habits", "POST", v); await refresh(); }),
        p.habits.length ? p.habits.map((x) => h("div", { class: "item" },
          h("input", { type: "checkbox", checked: x.done_today, "aria-label": `Done today: ${x.name}`,
            onchange: () => safely(async () => { await api(`/habits/${x.id}/toggle`, "POST"); await refresh(); }) }),
          h("div", { class: "grow" }, x.name, h("div", { class: "dots", title: "Last 7 days" }, x.last7.map((on) => h("i", { class: on ? "on" : "" })))),
          h("span", { class: "tag" }, `${x.streak} day streak`), del(x.name, `/habits/${x.id}`, refresh))) : empty("No habits yet."))),
  ];
}

const recordList = (rows, refresh, describe) => rows.length ? rows.slice(-15).reverse().map((r) => h("div", { class: "item" },
  h("span", { class: "tag" }, fmtDate(r.date)), h("div", { class: "grow" }, describe(r)), del(describe(r), `/records/${r.id}`, refresh))) : empty("Nothing logged yet.");

async function wellness(state, refresh) {
  const [p, all] = await Promise.all([api("/progress"), api("/records")]);
  const kinds = { water: "glasses of water", sleep: "hours of sleep", exercise: "minutes of exercise", food: "food", journal: "journal", medication: "medication taken" };
  return [
    ...head("Wellness", "A personal log. ARIA doesn't diagnose or give medical decisions."),
    h("div", { class: "grid" },
      card("Add entry", form([
        { name: "kind", label: "Type", options: Object.entries(kinds) }, { name: "value", label: "Amount", type: "number", min: 0, step: "any" },
        { name: "note", label: "Note (encrypted)", wide: true, maxlength: 4000 }, { name: "date", label: "Date", type: "date", value: today() },
      ], "Log", async (v) => { await api("/records", "POST", v); await refresh(); }),
        empty("For medication reminders, set a daily reminder under Tasks.")),
      card("Recent entries", recordList(all.filter((r) => r.kind in kinds), refresh, (r) => `${r.value || ""} ${kinds[r.kind]}${r.note ? " — " + r.note : ""}`.trim())),
      ["water", "sleep", "exercise"].map((k) => card(kinds[k], chart(p.days, p.series[k], kinds[k])))),
  ];
}

async function finance(state, refresh) {
  const [p, all] = await Promise.all([api("/progress"), api("/records")]);
  const cur = state.user.settings.currency;
  const money = (v) => cur + v.toLocaleString(undefined, { maximumFractionDigits: 2 });
  return [
    ...head("Finance", "Records and budgets only. ARIA cannot move money."),
    h("div", { class: "grid" },
      card("This month", h("p", {}, `Spent ${money(p.spent)}` + (p.budget ? ` of ${money(p.budget)}` : "")),
        p.budget > 0 && progressBar(Math.round((100 * p.spent) / p.budget)),
        Object.keys(p.spending).length ? donut({ text: money(p.spent), sub: "spent", format: money, segments: Object.entries(p.spending).sort((a, b) => b[1] - a[1])
          .map(([k, v], i) => ({ label: k, value: v, color: PALETTE[i % PALETTE.length] })) }) : empty("No spending recorded this month."),
        h("p", {}, `Total recorded savings: ${money(p.saved)}`),
        form([{ name: "budget", label: "Monthly budget", type: "number", min: 0, value: p.budget || "" }], "Save budget",
          async (v) => { state.user = await api("/settings", "PATCH", v); await refresh(); })),
      card("Add entry", form([
        { name: "kind", label: "Type", options: [["expense", "Expense"], ["income", "Income"], ["saving", "Saving"]] },
        { name: "value", label: "Amount", type: "number", required: true, min: 0, step: "any" },
        { name: "category", label: "Category", wide: true, maxlength: 40 }, { name: "date", label: "Date", type: "date", value: today() },
      ], "Add", async (v) => { await api("/records", "POST", v); await refresh(); })),
      card("Recent entries", recordList(all.filter((r) => ["expense", "income", "saving"].includes(r.kind)), refresh, (r) => `${r.kind} ${money(r.value)} ${r.category}`.trim()))),
  ];
}

async function profile(state, refresh) {
  const rows = await api("/memories");
  const groups = Object.groupBy ? Object.groupBy(rows, (m) => m.category) : rows.reduce((a, m) => ((a[m.category] ||= []).push(m), a), {});
  const row = (m) => h("div", { class: "item" }, h("div", { class: "grow" }, m.content),
    m.sensitive && h("span", { class: "tag warn" }, "sensitive"), m.confidence === "assumed" && h("span", { class: "tag" }, "assumed"),
    h("span", { class: "tag" }, m.source),
    h("button", { class: "ghost", "aria-label": `Edit ${m.content}`, onclick: () => safely(async () => {
      const content = prompt("Correct this memory", m.content);
      if (content?.trim()) { await api(`/memories/${m.id}`, "PATCH", { content }); await refresh(); }
    }) }, "✎"),
    del(m.content, `/memories/${m.id}`, refresh));
  return [
    ...head("Personal Profile", "Everything ARIA remembers about you. Correct or delete anything."),
    h("div", { class: "row" },
      h("button", { onclick: () => safely(async () => {
        const data = await api("/export");
        const a = h("a", { href: URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" })), download: "aria-data.json" });
        a.click(); URL.revokeObjectURL(a.href);
      }) }, "Export my data"),
      h("button", { onclick: () => (location.hash = "onboarding") }, "Answer the intro questions again")),
    h("div", { class: "grid" },
      card("Add a fact", form([{ name: "content", label: "Something ARIA should know", required: true, wide: true, maxlength: 400 }], "Remember",
        async (v) => { await api("/memories", "POST", v); await refresh(); })),
      Object.entries(groups).map(([name, items]) => card(name[0].toUpperCase() + name.slice(1), items.map(row))),
      !rows.length && card("Nothing yet", empty("ARIA learns from onboarding and from what you say in chat."))),
  ];
}

async function settings(state, refresh) {
  const [status, log] = await Promise.all([api("/status"), api("/actions")]);
  const s = state.user.settings;
  const save = (changes) => safely(async () => { state.user = await api("/settings", "PATCH", changes); state.applyTheme(); toast("Saved"); });
  const toggle = (key, label, help) => h("div", { class: "item" },
    h("input", { type: "checkbox", id: key, checked: s[key], onchange: (e) => save({ [key]: e.target.checked }) }),
    h("label", { class: "grow", for: key }, label, h("div", { class: "muted small" }, help)));
  const select = (key, label, options, number) => {
    const el = h("select", { onchange: (e) => save({ [key]: number ? Number(e.target.value) : e.target.value }) }, options.map(([v, t]) => h("option", { value: v }, t)));
    el.value = s[key];
    return h("label", { class: "field" }, label, el);
  };
  const voices = canSpeak ? speechSynthesis.getVoices().map((v) => [v.name, `${v.name} (${v.lang})`]) : [];
  return [
    ...head("Settings"),
    h("div", { class: "grid" },
      card("Permissions & privacy",
        select("level", "What ARIA may do", [[1, "1 · Observe: read only"], [2, "2 · Suggest actions"], [3, "3 · Prepare for my approval"], [4, "4 · Execute routine, reversible actions"]], true),
        toggle("remember", "Remember things I say", "Off stops new memories from conversations."),
        toggle("auto_plan", "Plan my day automatically", "Each day ARIA prepares your timetable from open tasks. You approve it unless you chose level 4."),
        toggle("allow_sensitive", "Allow sensitive memories", "Health, money and identity details. Stored encrypted and never added to AI context from memory."),
        toggle("ai_consent", "Use external AI", status.configured
          ? `Sends your messages, recent chat and a summary of your tasks, timetable, goals, habits, wellness totals, spending totals, settings and non-sensitive memories to ${status.provider}. That is how ARIA can see and help with the whole app.`
          : "No provider is configured on the server, so ARIA is offline. See the setup guide.")),
      card("Appearance & voice",
        select("theme", "Theme", [["dark", "Dark"], ["light", "Light"]]),
        select("language", "Voice language", [["en-IN", "English (India)"], ["en-US", "English (US)"], ["en-GB", "English (UK)"], ["hi-IN", "Hindi"], ["ta-IN", "Tamil"], ["te-IN", "Telugu"], ["mr-IN", "Marathi"], ["bn-IN", "Bengali"]]),
        select("voice", "Voice", [["", "Browser default"], ...voices]),
        select("rate", "Speaking speed", [[0.8, "Slow"], [1, "Normal"], [1.25, "Fast"]], true),
        toggle("speak_replies", "Read chat replies aloud", "Offline commands understand English only."),
        "Notification" in window && h("button", { onclick: () => Notification.requestPermission().then((r) => toast(`Notifications: ${r}`)) }, "Enable desktop notifications")),
      card("Action history", log.length ? log.slice(0, 30).map((a) => h("div", { class: "item" }, h("div", { class: "grow" }, a.summary),
        h("span", { class: "tag" }, a.status), h("span", { class: "tag" }, fmtDate(a.created_at)))) : empty("No actions yet.")),
      card("Delete account", empty("Permanently removes your account and all data."),
        form([{ name: "password", label: "Password", type: "password", required: true }], "Delete everything", async (v) => {
          if (!confirm("This cannot be undone. Delete your account?")) return;
          await api("/account/delete", "POST", v); location.hash = ""; location.reload();
        }))),
  ];
}

export const ROUTES = {
  home: ["⌂", "Home", home], chat: ["💬", "ARIA Chat", chat], schedule: ["🗓", "My Schedule", schedule],
  tasks: ["✓", "Tasks", tasks], progress: ["📈", "My Progress", progress], wellness: ["♡", "Wellness", wellness],
  finance: ["₹", "Finance", finance], profile: ["◉", "Profile", profile], settings: ["⚙", "Settings", settings],
};
