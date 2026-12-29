// Small DOM and API helpers. All user text goes in as text nodes, never as HTML.
export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "style") el.style.cssText = v;
    else if (["value", "checked", "disabled"].includes(k)) el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false));
  return el;
}

export async function api(path, method = "GET", body) {
  const res = await fetch("/api" + path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = Array.isArray(data.detail)
      ? data.detail.map((d) => `${d.loc.at(-1)}: ${d.msg}`).join("; ")
      : data.detail || "Something went wrong";
    throw Object.assign(new Error(detail), { status: res.status });
  }
  return data;
}

export function toast(message, { error = false, actions = [], sticky = false } = {}) {
  const el = h("div", { class: "toast" + (error ? " error" : ""), role: error ? "alert" : "status" }, h("div", {}, message));
  if (actions.length)
    el.append(h("div", { class: "row" }, actions.map(([label, fn]) =>
      h("button", { onclick: async () => { el.remove(); await safely(fn); } }, label))));
  document.getElementById("toasts").append(el);
  if (!sticky) setTimeout(() => el.remove(), error ? 6000 : 3500);
}

export async function safely(fn) {
  try { return await fn(); } catch (e) { toast(e.message, { error: true }); }
}

export const card = (title, ...body) => h("section", { class: "card" }, title && h("h2", {}, title), ...body);
export const empty = (text) => h("p", { class: "muted small" }, text);
export const fmtDate = (iso) => new Date(iso.length === 10 ? iso + "T00:00" : iso)
  .toLocaleDateString(undefined, { day: "numeric", month: "short" });
export const fmtTime = (iso) => new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
export const today = () => new Date().toLocaleDateString("en-CA");

// A form built from field specs; calls submit() with only the filled values.
export function form(fields, submitLabel, submit) {
  const inputs = fields.map((f) => {
    const el = f.options
      ? h("select", { name: f.name }, f.options.map(([v, label]) => h("option", { value: v }, label)))
      : h("input", { name: f.name, type: f.type || "text", required: f.required, step: f.step,
                     min: f.min, maxlength: f.maxlength, autocomplete: f.autocomplete, minlength: f.minlength });
    if (f.value !== undefined) el.value = f.value;
    return h("label", { class: "field" + (f.wide ? " wide" : "") }, f.label, el);
  });
  const button = h("button", { class: "primary", type: "submit" }, submitLabel);
  return h("form", {
    class: "form",
    onsubmit: async (e) => {
      e.preventDefault();
      const values = {};
      for (const f of fields) {
        const raw = e.target.elements[f.name].value;
        if (raw !== "") values[f.name] = f.number || f.type === "number" ? Number(raw) : raw;
      }
      button.disabled = true;
      await safely(() => submit(values));
      button.disabled = false;
    },
  }, inputs, button);
}

// ---- charts (inline SVG and CSS; no libraries) ----------------------------
const SVG = "http://www.w3.org/2000/svg";
export function svg(tag, attrs = {}, ...children) {
  const el = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined && v !== false) el.setAttribute(k, v);
  el.append(...children.flat(Infinity).filter(Boolean));
  return el;
}
let gradientId = 0;
export const PALETTE = ["var(--c1)", "var(--c2)", "var(--c3)", "var(--c4)", "var(--c5)", "var(--c6)"];

// A circular progress ring with the value in the middle.
export function ring({ pct = 0, text, size = 112, stroke = 11, from = "var(--violet)", to = "var(--blue)", label = "Progress" }) {
  const id = `ring${++gradientId}`, half = size / 2, r = (size - stroke) / 2, c = 2 * Math.PI * r;
  const value = Math.max(0, Math.min(100, Number(pct) || 0));
  const art = svg("svg", { viewBox: `0 0 ${size} ${size}`, width: size, height: size, "aria-hidden": "true" },
    svg("defs", {}, svg("linearGradient", { id, x1: "0", y1: "0", x2: "1", y2: "1" },
      svg("stop", { offset: "0", style: `stop-color:${from}` }), svg("stop", { offset: "1", style: `stop-color:${to}` }))),
    svg("circle", { cx: half, cy: half, r, fill: "none", class: "ring-track", "stroke-width": stroke }),
    value > 0 && svg("circle", { cx: half, cy: half, r, fill: "none", stroke: `url(#${id})`, "stroke-width": stroke, "stroke-linecap": "round",
      "stroke-dasharray": `${(c * value) / 100} ${c}`, transform: `rotate(-90 ${half} ${half})`, class: "ring-fill" }));
  return h("div", { class: "ring" + (size < 70 ? " sm" : ""), style: `width:${size}px;height:${size}px`, role: "img", "aria-label": `${label}: ${text ?? Math.round(value) + "%"}` },
    art, h("span", { class: "ring-text" }, text ?? Math.round(value) + "%"));
}

// A donut split into coloured segments, with a legend beside it.
export function donut({ segments, text, sub, format = (v) => String(v), size = 132, stroke = 18 }) {
  const live = segments.filter((s) => s.value > 0), total = live.reduce((a, s) => a + s.value, 0);
  const half = size / 2, r = (size - stroke) / 2, c = 2 * Math.PI * r;
  let used = 0;
  const art = svg("svg", { viewBox: `0 0 ${size} ${size}`, width: size, height: size, "aria-hidden": "true" },
    svg("circle", { cx: half, cy: half, r, fill: "none", class: "ring-track", "stroke-width": stroke }),
    total > 0 && live.map((s) => {
      const len = Math.max(0, (s.value / total) * c - (live.length > 1 ? 3 : 0));
      const node = svg("circle", { cx: half, cy: half, r, fill: "none", style: `stroke:${s.color}`, "stroke-width": stroke,
        "stroke-dasharray": `${len} ${c - len}`, "stroke-dashoffset": -used, transform: `rotate(-90 ${half} ${half})` });
      used += (s.value / total) * c;
      return node;
    }));
  return h("div", { class: "donut" },
    h("div", { class: "ring", style: `width:${size}px;height:${size}px`, role: "img",
      "aria-label": segments.map((s) => `${s.label} ${format(s.value)}`).join(", ") }, art,
      h("span", { class: "ring-text" }, text ?? "", sub && h("small", {}, sub))),
    h("ul", { class: "legend" }, segments.map((s) => h("li", {}, h("i", { style: `background:${s.color}` }),
      h("span", { class: "grow" }, s.label), h("b", {}, format(s.value))))));
}

// A vertical bar chart with grid lines; the last bar (today) is emphasised.
export function bars(days, values, unit = "") {
  const max = Math.max(1, ...values), fmt = (v) => (Number.isInteger(v) ? v : Math.round(v * 10) / 10);
  const dayName = (d) => new Date(d + "T00:00").toLocaleDateString(undefined, { weekday: "short" });
  return h("div", { class: "bars", role: "img", "aria-label": `${unit}: ${days.map((d, i) => `${dayName(d)} ${fmt(values[i])}`).join(", ")}` },
    h("div", { class: "zone" }, values.map((v, i) => h("div", { class: "col" + (i === values.length - 1 ? " now" : "") },
      h("span", { class: "val" }, v ? fmt(v) : ""), h("i", { style: `height:${Math.max(v ? 3 : 0, (v / max) * 82)}%` })))),
    h("div", { class: "labels" }, days.map((d, i) => h("span", { class: i === days.length - 1 ? "now" : "" }, dayName(d)))));
}
