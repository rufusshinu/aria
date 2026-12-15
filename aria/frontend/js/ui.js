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
