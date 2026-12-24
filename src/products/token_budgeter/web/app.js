import { $, action, api as call, busy, el, say, showUser } from "/static/common.js";
import { dailyChart } from "./chart.js";

const api = (path, ...rest) => call("/token-budgeter" + path, ...rest);
const POLL_MS = 1500, PAGE = 50;
const count = (n) => n.toLocaleString();
const many = (n, one, more = `${one}s`) => `${count(n)} ${n === 1 ? one : more}`;
const percent = (part) => `${Math.round(part * 100)}%`;
let log = null, timer = 0, prices = null;

function money(value) {
  const n = Number(value), size = Math.abs(n), digits = n === 0 || size >= 1 ? 2 : size >= 0.001 ? 4 : 6;
  return n.toLocaleString("en-US", { style: "currency", currency: "USD", minimumFractionDigits: digits, maximumFractionDigits: digits });
}
const row = (...cells) => el("tr", {}, ...cells.map((c) => (c instanceof HTMLTableCellElement ? c : el("td", {}, c))));
const number = (text) => el("td", { className: "number", textContent: text });
function table(heads, rows) {
  return el("div", { className: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, ...heads.map(([textContent, right]) => el("th", { scope: "col", textContent, className: right ? "number" : "" })))), el("tbody", {}, ...rows)));
}

// Logs
let oldest = null;
async function loadLogs(older = false) {
  const list = await api(`/logs?limit=${PAGE}` + (older && oldest ? `&before=${oldest}` : ""));
  oldest = list.at(-1)?.id ?? oldest;
  $("older").hidden = list.length < PAGE;
  if (!older) $("log-list").replaceChildren();
  const state = { reading: "Reading", failed: "Not read" };
  $("log-list").append(...list.map((x) => row(el("a", { href: `#log/${x.id}`, textContent: x.name }), x.calls === null ? state[x.status] : count(x.calls), x.known_cost === null ? "" : money(x.known_cost), `${new Date(x.created_at).toLocaleString()} by ${x.created_by}`)));
  if (!older && !list.length) $("log-list").append(row(el("td", { colSpan: 4, textContent: "No logs yet. Upload one, or use the example." })));
}
$("older").onclick = (e) => busy(e.target, "Loading…", () => loadLogs(true));
$("file").onchange = (e) => {
  if (!e.target.files.length) return;
  const data = new FormData(); data.append("file", e.target.files[0]);
  busy(e.target, "Uploading…", async () => { try { location.hash = `#log/${(await api("/logs", "POST", data)).id}`; } finally { e.target.value = ""; } });
};
$("sample").onclick = (e) => busy(e.target, "Adding…", async () => { location.hash = `#log/${(await api("/logs/sample", "POST")).id}`; });

// One log
async function openLog(id) { $("log-view").replaceChildren(); const fresh = await api(`/logs/${id}`); if (location.hash === `#log/${id}`) show(fresh); }
function show(fresh) { log = fresh; render(); follow(); }
const waiting = (x) => x.status === "reading" || x.advice_status === "working";
// Reading and advice run in the background, so look again until they are done.
function follow() {
  clearTimeout(timer);
  if (!log || !waiting(log)) return;
  const id = log.id;
  timer = setTimeout(async () => {
    try {
      const fresh = await api(`/logs/${id}`);
      if (log?.id !== id) return;
      if (waiting(fresh) && fresh.status === log.status) return follow();
      say("");
      if (log.status === "ready") showAdvice(fresh); else show(fresh);
    } catch (e) { if (log?.id === id) { say(e.message, true); follow(); } }
  }, POLL_MS);
}
function showAdvice(fresh) { log = fresh; $("advice").replaceWith(adviceSection(log)); follow(); }
function render() {
  const x = log, remove = action("Delete log", (e) => { if (confirm(`Delete “${x.name}”?`)) busy(e.target, "Deleting…", async () => { await api(`/logs/${x.id}`, "DELETE"); location.hash = "#logs"; }); });
  const parts = [el("h1", { textContent: x.name }), el("small", { textContent: `Added ${new Date(x.created_at).toLocaleString()} by ${x.created_by}` })];
  if (x.status === "reading") parts.push(el("p", { className: "note", textContent: "Reading the log. This takes a few seconds." }));
  if (x.status === "failed") parts.push(el("p", { className: "note", textContent: `This log was not read. ${x.error}` }));
  $("log-view").replaceChildren(...parts);
  if (x.status === "ready") {
    const a = x.analysis, width = Math.max(300, Math.min(1080, $("log-view").clientWidth - 40));
    $("log-view").append(figures(a), ...warnings(a), spendSection("Cost per feature", "Feature", a.features, a.known_cost), cachingSection(a), daysSection(a, width), forecastSection(x), adviceSection(x), spendSection("Cost per model", "Model", a.models, a.known_cost));
  }
  $("log-view").append(el("div", { className: "row" }, remove));
}
function figures(a) {
  const days = `${a.first_call.slice(0, 10)} to ${a.last_call.slice(0, 10)}`;
  return el("div", { className: "figures" }, ...[["Known cost", money(a.known_cost)], ["Calls", count(a.calls)], ["Days (UTC)", days]].map(([label, value]) => el("div", {}, el("small", { textContent: label }), el("strong", { textContent: value }))));
}
function warnings(a) {
  const out = [];
  if (a.unpriced.length) out.push(el("div", { className: "note" }, "Not in the costs, because the price is unknown:", el("ul", {}, ...a.unpriced.map((u) => el("li", { textContent: `${many(u.calls, "call")}: ${u.reason}` }))), el("a", { href: "#prices", textContent: "Add the price" }), ", then upload the log again."));
  if (a.rejected_count) out.push(el("details", { className: "note" }, el("summary", { textContent: `${many(a.rejected_count, "row")} could not be used` }), el("ul", {}, ...a.rejected.map((textContent) => el("li", { textContent }))), a.rejected_count > a.rejected.length && el("p", { textContent: `The first ${a.rejected.length} are shown.` })));
  return out;
}
function spendSection(title, what, rows, total) {
  return el("section", { className: "block" }, el("h2", { textContent: title }), table([[what], ["Calls", 1], ["Cost", 1], ["Share"], ["Per call", 1], ["Without price", 1]], rows.map((r) => {
    const priced = r.calls - r.unpriced, share = Number(total) ? r.cost / total : 0, bar = el("span", { className: "bar" });
    bar.style.width = percent(share);
    return row(r.name, number(count(r.calls)), number(priced ? money(r.cost) : "Unknown"), el("td", { className: "share" }, priced > 0 && bar, el("small", { textContent: priced ? percent(share) : "" })), number(priced ? money(r.cost / priced) : ""), number(r.unpriced ? count(r.unpriced) : ""));
  })));
}
function cachingSection(a) {
  const saving = (c) => (c.saving === null ? "Unknown" : Number(c.saving) < 0 ? el("span", { className: "extra", textContent: `Costs ${money(-c.saving)} more` }) : `Saves ${money(c.saving)}`);
  return el("section", { className: "block" }, el("h2", { textContent: "What a prompt cache would save" }), el("p", { textContent: "The log is replayed as if the shared start of each prompt had a 5-minute cache. The cost of writing the cache is included." }),
    a.caching.length ? table([["Shared prompt start"], ["Over this log"], ["Calls that use it", 1], ["Tokens", 1], ["Note"]], a.caching.map((c) => row(el("td", {}, `${c.feature}: ${c.prefix_id}`, el("br"), el("small", { textContent: c.model })), saving(c), number(`${count(c.hits)} of ${count(c.calls)}`), number(count(c.prefix_tokens)), c.note))) : el("p", { className: "soft", textContent: "No calls without a cache have prefix_id and prefix_tokens. Log both to see what a cache would save." }),
    a.caching_left_out > 0 && el("p", { className: "soft", textContent: `${many(a.caching_left_out, "smaller entry", "smaller entries")} not shown.` }));
}
function daysSection(a, width) {
  return el("section", { className: "block" }, el("h2", { textContent: "Known cost per day" }), dailyChart(a.days, money, width), el("details", {}, el("summary", { textContent: "Show as a table" }), table([["Day (UTC)"], ["Cost", 1]], a.days.map((d) => row(d.day, number(money(d.cost)))))));
}
function forecastSection(x) {
  const result = el("div", { ariaLive: "polite" });
  const form = el("form", { className: "ask" }, el("label", {}, "Days ahead", el("input", { name: "days", type: "number", min: 1, max: 366, value: 30, required: true })), el("label", {}, "Budget in dollars, optional", el("input", { name: "budget", type: "number", min: 0, max: 1000000000, step: "any" })),
    el("label", { className: "check" }, el("input", { name: "drop", type: "checkbox" }), "The last day is not complete"), el("button", { textContent: "Forecast" }));
  form.onsubmit = (e) => { e.preventDefault(); busy(e.submitter, "Calculating…", async () => result.replaceChildren(...await forecastText(x, form.elements))); };
  if (x.analysis.days.length < 7) return el("section", { className: "block" }, el("h2", { textContent: "Forecast" }), el("p", { className: "soft", textContent: "A forecast needs a log of at least 7 days." }));
  forecastText(x, form.elements).then((parts) => result.replaceChildren(...parts), (e) => say(e.message, true));
  return el("section", { className: "block" }, el("h2", { textContent: "Forecast" }), form, result);
}
async function forecastText(x, fields) {
  const query = new URLSearchParams({ days: fields.days.value, drop_last_day: fields.drop.checked });
  if (fields.budget.value) query.set("budget", fields.budget.value);
  const f = await api(`/logs/${x.id}/forecast?${query}`), last = x.analysis.days.at(fields.drop.checked ? -2 : -1).day, tested = f.backtest_error === null ? "There was not enough history to test it." : `For the last week it was ${percent(f.backtest_error)} off.`;
  return [el("div", { className: "figures" }, el("div", {}, el("small", { textContent: `${many(f.days, "day")} after ${last}` }), el("strong", { textContent: money(f.total) })), el("div", {}, el("small", { textContent: "Rough range" }), el("strong", { textContent: `${money(f.low)} to ${money(f.high)}` }))),
    f.over_budget !== null && el("p", { className: f.over_budget ? "over" : "", textContent: f.over_budget ? `Over budget: ${money(fields.budget.value)} runs out around ${f.exhausted_on}.` : Number(f.high) > Number(fields.budget.value) ? `Probably within the budget of ${money(fields.budget.value)}, but the range reaches above it.` : `Within the budget of ${money(fields.budget.value)}, also at the top of the range.` }),
    el("p", { className: "soft", textContent: `Method: ${f.method}. ${tested} The range is for steady spend. If spend keeps growing, expect more. Launches and price changes are not foreseen.${f.unpriced_calls ? ` ${many(f.unpriced_calls, "call")} without a known price are left out, so the real cost is higher.` : ""}` })].filter(Boolean);
}
function adviceSection(x) {
  const working = x.advice_status === "working", a = x.advice;
  const ask = action(a ? "Ask again" : "Ask the AI what to do first", (e) => busy(e.target, "Starting…", async () => showAdvice(await api(`/logs/${x.id}/advice`, "POST"))), "main");
  ask.disabled = working;
  const item = (s, reason) => el("article", {}, el("h3", { textContent: `${s.feature}: ${s.action}` }), el("p", { textContent: s.why }), reason && el("p", { className: "over", textContent: `Rejected: ${reason}` }));
  return el("section", { id: "advice", className: "block" }, el("h2", { textContent: "Advice" }), el("p", { textContent: "The totals above, with your feature names, are sent to Anthropic. A suggestion with a number that is not in the report is rejected." }),
    working && el("p", { className: "note", textContent: "Writing advice. This can take a minute." }), x.advice_error && el("p", { className: "note", textContent: `No new AI advice: ${x.advice_error}` }), el("div", { className: "row" }, ask),
    a && el("h3", { textContent: "AI suggestions, with checked numbers" }), a && !a.verified.length && el("p", { textContent: "No suggestion passed the checks." }), ...(a ? a.verified.map((s) => item(s)) : []),
    a?.rejected.length > 0 && el("details", {}, el("summary", { textContent: `${many(a.rejected.length, "suggestion")} rejected` }), ...a.rejected.map((r) => item(r.suggestion, r.reason))));
}

// Prices
const RATES = ["input", "output", "cache_read", "cache_write_5m_multiplier"], SIZES = ["max_prompt_tokens", "min_cacheable_tokens"];
async function loadPrices() {
  prices = await api("/prices");
  $("checked").textContent = `US dollars per million tokens. The built-in prices were checked on ${prices.checked}. Compare them with your contract. A change is used for logs that you upload from now on.`;
  const own = new Set(prices.own.map((p) => p.model)), known = (v) => (v === null ? "Unknown" : `$${Number(v)}`);
  const line = (model, p, mine) => row(el("td", {}, model, el("br"), el("small", { textContent: mine ? `Added by ${mine.changed_by}` : "Built in" })), known(p.input), known(p.output), known(p.cache_read), known(p.input === null || p.cache_write_5m_multiplier === null ? null : +(p.input * p.cache_write_5m_multiplier).toPrecision(6)), p.max_prompt_tokens ? `${count(p.max_prompt_tokens)} tokens` : "Any size",
    el("td", {}, action(mine ? "Edit" : "Replace", () => editPrice(model, p, mine?.revision ?? 0)), " ", mine && action("Delete", (e) => { if (confirm(`Delete your price for ${model}?`)) busy(e.target, "Deleting…", async () => { await api(`/prices?model=${encodeURIComponent(model)}`, "DELETE"); await loadPrices(); }); })));
  $("price-list").replaceChildren(...prices.own.map((p) => line(p.model, p.price, p)), ...Object.entries(prices.built_in).filter(([m]) => !own.has(m)).map(([m, p]) => line(m, p, null)));
}
function editPrice(model, price, revision) {
  const fields = $("price-form").elements;
  fields.model.value = model; $("price-form").dataset.revision = revision;
  for (const name of [...RATES, ...SIZES]) fields[name].value = price[name] === null ? "" : Number(price[name]);
  $("price-title").textContent = `Price for ${model}`; fields.input.focus();
}
$("price-form").onreset = () => { delete $("price-form").dataset.revision; $("price-title").textContent = "Add a model"; };
$("price-form").onsubmit = (e) => {
  e.preventDefault();
  const form = e.target, fields = form.elements, model = fields.model.value.trim(), price = {};
  for (const name of RATES) price[name] = fields[name].value || null;
  for (const name of SIZES) price[name] = fields[name].value ? Number(fields[name].value) : null;
  busy(e.submitter, "Saving…", async () => { await api("/prices", "PUT", { model, price, revision: Number(form.dataset.revision ?? 0) }); form.reset(); await loadPrices(); return "Price saved."; });
};

const VIEWS = { logs: () => loadLogs(), log: openLog, prices: loadPrices };
async function route() {
  const [name, id] = location.hash.slice(1).split("/"), view = VIEWS[name] && (name !== "log" || id) ? name : "logs";
  clearTimeout(timer); log = null;
  for (const v of Object.keys(VIEWS)) $(`${v}-view`).hidden = v !== view;
  document.querySelectorAll("nav a").forEach((a) => (a.hash === `#${view === "log" ? "logs" : view}` ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
  say("Loading…");
  try { await VIEWS[view](id); say(""); } catch (e) { say(e.message, true); }
}
addEventListener("hashchange", route);
showUser().then(route, (e) => say(e.message, true));
