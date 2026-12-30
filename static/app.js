const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const rp = (n) => "Rp " + Math.round(n || 0).toLocaleString("id-ID");
const STATUS_LABEL = { draft: "Draft", quoted: "Quote sent", approved: "Approved", in_progress: "In progress", delivered: "Delivered", paid: "Paid", lost: "Lost" };
const NEXT = { draft: ["quoted", "Mark quote sent"], quoted: ["approved", "Customer approved"], approved: ["in_progress", "Start work"], in_progress: ["delivered", "Delivered"], delivered: ["paid", "Paid"] };

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}
let toastTimer;
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), 2400);
}

// ---------- tabs ----------
$$(".tab").forEach((b) => b.addEventListener("click", () => {
  $$(".tab").forEach((x) => x.classList.toggle("active", x === b));
  $$(".panel").forEach((p) => p.classList.toggle("active", p.id === "tab-" + b.dataset.tab));
  if (b.dataset.tab === "ledger") loadLedger();
  if (b.dataset.tab === "brief") loadBrief();
  if (b.dataset.tab === "how") loadStatus(true);
  if (b.dataset.tab === "settings") loadPricebook();
}));

// ---------- sweater ----------
const sweaterBtn = $("#sweater-toggle");
function setSweater(on) {
  document.body.classList.toggle("sweater", on);
  sweaterBtn.setAttribute("aria-pressed", String(on));
  sweaterBtn.textContent = on ? "🪵 Back to the workshop" : "🧶 Sweater mode";
  try { localStorage.setItem("sweater", on ? "1" : "0"); } catch (e) {}
}
sweaterBtn.addEventListener("click", () => setSweater(!document.body.classList.contains("sweater")));
try { if (localStorage.getItem("sweater") === "1") setSweater(true); } catch (e) {}

// ---------- status ----------
const wib = (iso) => { try { return new Date(iso).toLocaleString("en-GB", { timeZone: "Asia/Jakarta", hour: "2-digit", minute: "2-digit", second: "2-digit", day: "numeric", month: "short" }) + " WIB"; } catch (e) { return iso; } };
let FX = null;
async function loadStatus(detail = false) {
  try {
    const s = await api("/api/status");
    const pill = $("#conn-pill");
    const c = s.connector || {};
    FX = s.fx || FX;
    const n = (c.connections || []).length;
    if (c.connected) {
      pill.textContent = "● " + n + " Sprites connector" + (n === 1 ? "" : "s") + " live · model: " + c.provider;
      pill.className = "pill ok";
    } else if (c.fx && c.fx.connected) {
      pill.textContent = "● " + n + " Sprites connector" + (n === 1 ? "" : "s") + " live · reader: local rules";
      pill.className = "pill ok";
    } else {
      pill.textContent = "● local reader · " + (c.error || "no connector");
      pill.className = "pill warn";
    }
    pill.title = "Click for live connector evidence";
    $("#ledger-count").textContent = s.jobs;
    if (detail) {
      $("#conn-list").innerHTML = (c.connections || []).map((x) => `<div class="conn"><b>${esc(x.name || x.provider)}</b><span>${esc(x.provider)} · ${esc(x.upstream_host || "")}</span><code>${esc(x.gateway_base_url)}</code></div>`).join("") +
        (c.connected ? "" : `<div class="conn off"><b>Model connector</b><span>${esc(c.error || "not granted")}: the local reader is used. Grant a model connector and the agent switches by itself.</span></div>`) ||
        '<p class="muted">Not running on a Sprite.</p>';
      const calls = s.gateway_calls || [];
      $("#calls").innerHTML = calls.length ? `<table><thead><tr><th>When</th><th>Connector</th><th>Path</th><th class="num">Status</th><th class="num">ms</th><th>Gateway request id</th></tr></thead><tbody>${calls.map((x) => `<tr><td>${esc(wib(x.at))}</td><td>${esc(x.kind === "fx" ? "exchange rates" : "model")} · ${esc(x.provider)}</td><td><code>${esc(String(x.path).split("?")[0])}</code></td><td class="num">${esc(x.status)}</td><td class="num">${esc(x.ms)}</td><td><code>${esc(x.request_id || "")}</code></td></tr>`).join("")}</tbody></table>` : '<p class="muted">No gateway calls yet.</p>';
      $("#evidence-live").textContent = JSON.stringify(s, null, 2);
    }
  } catch (e) {
    $("#conn-pill").textContent = "status unavailable";
  }
}
$("#conn-pill").addEventListener("click", () => openTab("how"));
function openTab(name) { const b = document.querySelector('.tab[data-tab="' + name + '"]'); if (b) b.click(); }

// ---------- samples ----------
async function loadSamples() {
  const { samples } = await api("/api/samples");
  $("#samples").innerHTML = samples.map((s, i) => `<button class="chip" data-i="${i}">${esc(s.label)}</button>`).join("");
  $$("#samples .chip").forEach((b) => b.addEventListener("click", () => {
    $("#message").value = samples[+b.dataset.i].text;
    $$("#samples .chip").forEach((x) => x.classList.toggle("on", x === b));
    $("#go").click();
  }));
}
let heroIdx = 0;
$("#hero-try").addEventListener("click", async () => {
  const { samples } = await api("/api/samples");
  const order = [4, 5, 6, 3, 0];
  const s = samples[order[heroIdx++ % order.length]];
  openTab("intake");
  $("#message").value = s.text;
  $("#go").click();
});
$("#hero-how").addEventListener("click", () => openTab("how"));

// ---------- intake ----------
function highlight(message, evidence, rejected) {
  const spans = [];
  const low = message.toLowerCase();
  const add = (quote, bad) => {
    const q = (quote || "").trim().toLowerCase();
    if (!q) return;
    let from = 0;
    while (true) {
      const i = low.indexOf(q, from);
      if (i < 0) break;
      spans.push([i, i + q.length, bad]);
      from = i + q.length;
    }
  };
  evidence.forEach((e) => add(e.quote, false));
  spans.sort((a, b) => a[0] - b[0] || b[1] - a[1]);
  let out = "", pos = 0;
  for (const [a, b, bad] of spans) {
    if (a < pos) continue;
    out += esc(message.slice(pos, a)) + `<mark class="${bad ? "bad" : ""}">` + esc(message.slice(a, b)) + "</mark>";
    pos = b;
  }
  return out + esc(message.slice(pos));
}

function fmtVal(v) {
  if (v && typeof v === "object" && "currency" in v) return v.currency === "IDR" ? rp(v.amount) : v.currency + " " + Number(v.amount).toLocaleString("en-US");
  if (v && typeof v === "object") return Object.entries(v).map(([k, x]) => `${k} ${x}`).join(" × ") + " cm";
  if (typeof v === "number" && v >= 100000) return rp(v);
  return String(v);
}

function renderBoards(b) {
  const BL = b.board_cm.length;
  return `<div class="boards">` + b.boards.slice(0, 14).map((pieces) => {
    const total = pieces.reduce((s, p) => s + p.length_cm, 0);
    return `<div class="board">` + pieces.map((p) => `<span style="width:${(100 * p.length_cm / BL).toFixed(2)}%" title="${esc(p.part)} ${p.length_cm} cm">${(100 * p.length_cm / BL) >= 9 ? esc(p.part.split(" ")[0]) + " " + p.length_cm : ""}</span>`).join("") +
      (total < BL ? `<span style="flex:1;background:transparent;border:0"></span>` : "") + `</div>`;
  }).join("") + (b.boards.length > 14 ? `<div class="muted">… and ${b.boards.length - 14} more boards</div>` : "") + `</div>`;
}

const fmtAny = (v) => (v && typeof v === "object") ? fmtVal(v) : String(v);
function soBox(so) {
  if (!so || so.state === "off") return "";
  if (so.state === "pending") return `<div class="so pending"><span class="spin"></span> <b>Second opinion:</b> the model is reading the same message through the <b>${esc(so.provider || "model")}</b> Sprites connector. Free models can take 10 to 60 seconds; the same checker will verify its answer.</div>`;
  if (so.state !== "done") return `<div class="so off"><b>Second opinion skipped:</b> ${esc(so.detail || so.state)}</div>`;
  const dis = (so.disagree || []).map((d) => `<li><b>${esc(d.field)}</b>: local reader “${esc(fmtAny(d.local))}”, model “${esc(fmtAny(d.model))}”. Kept the local value; please check.</li>`).join("");
  return `<div class="so done">🤖 <b>Second opinion from ${esc(so.model || "the model")}</b> via the ${esc(so.provider)} Sprites connector (${esc(so.ms)} ms${so.request_id ? ", gateway request <code>" + esc(so.request_id) + "</code>" : ""}).
    <div>Agrees on <b>${so.agree}</b> fact(s)${(so.added || []).length ? " · added <b>" + so.added.map(esc).join(", ") + "</b> (checked against the message, quote re-priced)" : " · added nothing new"}${(so.rejected || []).length ? " · <b>" + so.rejected.length + "</b> model claim(s) rejected by the checker" : ""}.</div>
    ${dis ? "<ul>" + dis + "</ul>" : ""}</div>`;
}
function factCards(evidence) {
  // Local facts first; a model fact that says the same thing becomes a "model agrees" tick, a new one gets its own card.
  const local = evidence.filter((e) => e.by !== "model");
  const model = evidence.filter((e) => e.by === "model");
  const same = (a, b) => a.field === b.field && JSON.stringify(a.value) === JSON.stringify(b.value);
  const card = (e, agreed) => `<div class="fact${e.by === "model" ? " by-model" : ""}"><div class="k">${esc(e.field)}${e.by === "model" ? " · added by model" : ""}${agreed ? ' <span class="agree" title="The model read the same value">✓ model</span>' : ""}</div><div class="v">${esc(fmtVal(e.value))}</div><div class="q">“${esc(e.quote.trim())}”</div></div>`;
  return local.map((e) => card(e, model.some((m) => same(m, e)))).join("") +
    model.filter((m) => !local.some((e) => e.field === m.field)).map((m) => card(m, false)).join("");
}
let pollTimer = null;
function pollSecondOpinion(jid, tries = 0) {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(async () => {
    try {
      const j = await api("/api/jobs/" + jid);
      if (j.second_opinion && j.second_opinion.state === "pending" && tries < 40) return pollSecondOpinion(jid, tries + 1);
      if (currentJob === jid) renderResult({ ...j, saved: j, trace: lastTrace }, false);
      loadStatus();
    } catch (e) {}
  }, 2500);
}
let currentJob = null, lastTrace = [];
function renderResult(r, scroll = true) {
  const q = r.quote;
  r.trace = r.trace || [];
  currentJob = r.saved ? r.saved.id : null;
  lastTrace = r.trace;
  const so = r.second_opinion || (r.saved && r.saved.second_opinion);
  const el = $("#result");
  el.hidden = false;
  const lines = q.lines.map((ln) => `
    <h3>${ln.quantity} × ${esc(ln.item)} · ${esc(ln.wood_label)} · ${ln.outer_cm.length}×${ln.outer_cm.width}×${ln.outer_cm.height} cm${ln.doors ? " · " + ln.doors + " doors" : ""}${ln.finish ? " · " + esc(ln.finish) : ""}${ln.assumed_dimensions.length ? ' <span class="muted">(standard size used for ' + esc(ln.assumed_dimensions.join(", ")) + ')</span>' : ""}</h3>
    <table><thead><tr><th>Part</th><th class="num">Qty</th><th class="num">L (cm)</th><th class="num">W (cm)</th><th class="num">T (cm)</th></tr></thead>
    <tbody>${ln.cut_list.map((p) => `<tr><td>${esc(p.part)}</td><td class="num">${p.qty * ln.quantity}</td><td class="num">${p.length_cm}</td><td class="num">${p.width_cm}</td><td class="num">${p.thickness_cm}</td></tr>`).join("")}</tbody></table>
    <p class="muted">Boards of ${ln.boards.board_cm.length}×${ln.boards.board_cm.width} cm needed: <b>${ln.boards.boards_needed}</b> · wood used ${ln.boards.utilization_pct}% · ${ln.labor_hours} labour hours</p>
    ${renderBoards(ln.boards)}`).join("");
  el.innerHTML = `
    <div class="card">
      <div class="row between"><h2>1 · What the customer said, checked</h2><span class="pill ${r.reader.startsWith("model") ? "ok" : "warn"}">read by ${esc(r.reader)}</span></div>
      ${(r.job.flags || []).map((f) => `<div class="flag">🛡️ ${esc(f)}</div>`).join("")}
      ${soBox(so)}
      <div class="trace">${r.trace.map((t) => `<span><b>${esc(t.step)}</b> · ${esc(t.detail)}</span>`).join("")}</div>
      <div class="msg" style="margin-top:12px">${highlight(r.saved ? r.saved.message : $("#message").value, r.evidence, r.rejected)}</div>
      <div class="facts">${factCards(r.evidence) || '<p class="muted">No order details found in this message.</p>'}</div>
      ${r.rejected.length ? `<div class="rejected"><b>${r.rejected.length} claim(s) dropped because the customer did not write them:</b><ul>${r.rejected.map((x) => `<li>${x.by === "model" ? "<b>model</b> · " : ""}${esc(x.field)}: “${esc(fmtAny(x.value))}” (quoted “${esc(x.quote || "")}”): ${esc(x.reason)}</li>`).join("")}</ul></div>` : ""}
    </div>
    <div class="card">
      <h2>2 · Quote and cut list <span class="muted" style="font-size:14px">(computed by code)</span></h2>
      <div class="quote-grid">
        <div>${lines || '<p class="muted">No furniture items recognised.</p>'}</div>
        <div>
          <div class="totals">
            <div><span>Wood</span><span>${rp(q.materials)}</span></div>
            <div><span>Labour</span><span>${rp(q.labor)}</span></div>
            <div><span>Finishing</span><span>${rp(q.finish)}</span></div>
            <div><span>Delivery</span><span>${rp(q.delivery)}</span></div>
            <div><span>Workshop margin</span><span>${rp(q.margin)}</span></div>
            <div class="grand"><span>Total</span><span>${rp(q.total)}</span></div>
            <div><span>Deposit ${q.deposit_pct}%</span><span>${rp(q.deposit)}</span></div>
            ${q.fx ? `<div class="fxline"><span>≈ in ${esc(q.fx.currency)}</span><span>${esc(q.fx.currency)} ${Number(q.fx.total).toLocaleString("en-US", { maximumFractionDigits: 0 })}</span></div>` : ""}
          </div>
          <div class="cur-switch" id="cur-switch"></div>
          ${q.fx ? `<div class="muted tiny">ECB reference rate of ${esc(q.fx.date)}, fetched through the exchange-rate Sprites connector (gateway request <code>${esc(q.fx.request_id || "cached")}</code>).</div>` : ""}
          ${q.budget_note ? `<div class="note">${esc(q.budget_note)}</div>` : ""}
          ${q.warnings.map((w) => `<div class="note">${esc(w)}</div>`).join("")}
        </div>
      </div>
    </div>
    <div class="card">
      <div class="row between"><h2>3 · Reply draft</h2>
        <div class="seg"><button data-lang="id" class="on">Bahasa Indonesia</button><button data-lang="en">English</button></div></div>
      <div class="reply" id="reply">${esc(r.reply_id)}</div>
      <div class="row">
        <button class="btn" id="copy-reply">Copy reply</button>
        ${r.saved ? `<span class="muted">Saved as job #${r.saved.num || r.saved.id} on your promise ledger. Nothing is sent to the customer automatically.</span>` : ""}
      </div>
    </div>`;
  let lang = "id";
  $$(".seg button", el).forEach((b) => b.addEventListener("click", () => {
    lang = b.dataset.lang;
    $$(".seg button", el).forEach((x) => x.classList.toggle("on", x === b));
    $("#reply").textContent = lang === "id" ? r.reply_id : r.reply_en;
  }));
  $("#copy-reply").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText($("#reply").textContent); toast("Reply copied"); } catch (e) { toast("Copy failed"); }
  });
  renderCurSwitch(q);
  $$(".steps li").forEach((li) => li.classList.add("done"));
  if (so && so.state === "pending" && r.saved) pollSecondOpinion(r.saved.id);
  if (!scroll) return;
  if (document.body.classList.contains("sweater")) confetti();
  el.scrollIntoView({ behavior: "smooth", block: "start" });
}

function renderCurSwitch(q) {
  const box = $("#cur-switch");
  if (!box || !FX || !FX.rates) return;
  const curs = ["IDR", "USD", "SGD", "EUR", "AUD", "JPY"].filter((c) => c === "IDR" || FX.rates[c]);
  box.innerHTML = '<span class="muted tiny">Show total in</span> ' + curs.map((c) => `<button class="btn small" data-c="${c}">${c}</button>`).join("") + '<div class="cur-out muted tiny"></div>';
  $$("button", box).forEach((b) => b.addEventListener("click", () => {
    const c = b.dataset.c;
    $$("button", box).forEach((x) => x.classList.toggle("primary", x === b));
    $(".cur-out", box).textContent = c === "IDR" ? rp(q.total) : `${c} ${(q.total * FX.rates[c]).toLocaleString("en-US", { maximumFractionDigits: c === "JPY" ? 0 : 2 })} (ECB rate of ${FX.date}, via Sprites connector)`;
  }));
}
function confetti() {
  const em = ["🎄", "❄️", "🦌", "🎁", "⭐", "🧦", "🔔"];
  for (let i = 0; i < 28; i++) {
    const s = document.createElement("span");
    s.className = "confetti";
    s.textContent = em[i % em.length];
    s.style.left = Math.random() * 100 + "vw";
    s.style.animationDelay = Math.random() * 0.6 + "s";
    s.style.fontSize = 16 + Math.random() * 22 + "px";
    document.body.appendChild(s);
    setTimeout(() => s.remove(), 3200);
  }
}

$("#go").addEventListener("click", async () => {
  const message = $("#message").value.trim();
  if (!message) { toast("Paste a message first"); return; }
  const btn = $("#go");
  btn.disabled = true;
  $("#go-status").textContent = "Reading, checking, pricing…";
  $$(".steps li").forEach((li) => li.classList.remove("done"));
  try {
    const r = await api("/api/intake", { method: "POST", body: JSON.stringify({ message }) });
    renderResult(r);
    loadStatus();
  } catch (e) {
    toast(e.message);
  } finally {
    btn.disabled = false;
    $("#go-status").textContent = "";
  }
});

// ---------- ledger ----------
let ledgerFilter = "open";
async function loadLedger() {
  const { jobs } = await api("/api/jobs");
  const filters = [["open", "Open"], ["all", "All"], ["paid", "Paid"], ["lost", "Lost"]];
  $("#filters").innerHTML = filters.map(([k, l]) => `<button class="btn small ${ledgerFilter === k ? "primary" : ""}" data-f="${k}">${l}</button>`).join("");
  $$("#filters button").forEach((b) => b.addEventListener("click", () => { ledgerFilter = b.dataset.f; loadLedger(); }));
  const shown = jobs.filter((j) => ledgerFilter === "all" ? true : ledgerFilter === "open" ? !["paid", "lost"].includes(j.status) : j.status === ledgerFilter);
  $("#ledger-count").textContent = jobs.length;
  $("#ledger").innerHTML = shown.map((j) => {
    const items = (j.job.items || []).map((it) => `${it.quantity || 1} × ${esc(it.type)}`).join(", ") || "no items";
    const nx = NEXT[j.status];
    return `<div class="job" data-id="${j.id}">
      <div>
        <h3>#${j.num || j.id} · ${esc(j.customer || "Unnamed customer")} ${j.is_sample ? '<span class="muted" style="font-size:12px">(sample)</span>' : ""}</h3>
        <div class="meta">${items} · <b>${rp(j.quote.total)}</b>${j.deadline ? " · due " + esc(j.deadline) : ""} · <span class="status ${j.status}">${STATUS_LABEL[j.status] || j.status}</span></div>
        <div class="meta" style="margin-top:4px">“${esc(j.message.slice(0, 140))}${j.message.length > 140 ? "…" : ""}”</div>
      </div>
      <div class="actions">
        ${nx ? `<button class="btn small primary" data-act="next" data-to="${nx[0]}">${nx[1]}</button>` : ""}
        <button class="btn small" data-act="open">Open</button>
        ${!["lost", "paid"].includes(j.status) ? '<button class="btn small" data-act="lost">Lost</button>' : ""}
        <button class="btn small" data-act="delete">Delete</button>
      </div></div>`;
  }).join("") || '<p class="muted">No jobs here yet.</p>';
  $$("#ledger .job").forEach((row) => {
    const id = row.dataset.id;
    $$("button", row).forEach((b) => b.addEventListener("click", async () => {
      const act = b.dataset.act;
      if (act === "next") await api("/api/jobs/" + id, { method: "PATCH", body: JSON.stringify({ status: b.dataset.to }) });
      if (act === "lost") await api("/api/jobs/" + id, { method: "PATCH", body: JSON.stringify({ status: "lost" }) });
      if (act === "delete") { if (!confirm("Delete this job from your sandbox?")) return; await api("/api/jobs/" + id, { method: "DELETE" }); }
      if (act === "open") {
        const j = jobs.find((x) => String(x.id) === id);
        $$(".tab").forEach((x) => x.classList.toggle("active", x.dataset.tab === "intake"));
        $$(".panel").forEach((p) => p.classList.toggle("active", p.id === "tab-intake"));
        $("#message").value = j.message;
        renderResult({ ...j, saved: j });
        return;
      }
      loadLedger();
    }));
  });
}

$("#reset-sandbox").addEventListener("click", async () => {
  if (!confirm("Reset your sandbox to the three sample jobs?")) return;
  await api("/api/reset", { method: "POST", body: "{}" });
  toast("Sandbox reset");
  loadLedger();
});

// ---------- brief ----------
function renderBrief(b) {
  $("#brief-auto").innerHTML = b.automation_ran_at ? `⏰ Today's brief was first written by the 07:00 Sprites automation at ${esc(wib(b.automation_ran_at))}.` : "⏰ The 07:00 WIB Sprites automation writes this brief every morning; you can also run it now.";
  $("#brief").innerHTML = `
    <div class="brief-sum">
      <div class="stat"><b>${esc(b.day)}</b>today (WIB)</div>
      <div class="stat"><b>${b.open_jobs}</b>open jobs</div>
      <div class="stat"><b>${rp(b.value_in_play)}</b>value in play</div>
    </div>
    <p>${esc(b.summary)}</p>
    ${b.actions.map((a) => `<div class="action p${a.priority}"><div class="dot"></div><div><b>${esc(a.customer)}</b> · ${esc(a.action)}<div class="muted">${esc(a.why)} · job #${a.num || a.job_id}</div></div></div>`).join("")}`;
}
async function loadBrief() { renderBrief(await api("/api/brief")); }
$("#brief-run").addEventListener("click", async () => { renderBrief(await api("/api/brief/run", { method: "POST" })); toast("Brief updated"); });

// ---------- price book ----------
async function loadPricebook() {
  const pb = await api("/api/pricebook");
  const fields = [
    ["waste_pct", "Waste allowance (%)"], ["labor_hour_rate", "Labour per hour (Rp)"], ["finish_per_m2", "Finishing per m² (Rp)"],
    ["delivery_flat", "Delivery (Rp)"], ["margin_pct", "Workshop margin (%)"], ["deposit_pct", "Deposit (%)"], ["quote_valid_days", "Quote valid (days)"],
  ];
  $("#pb-form").innerHTML = fields.map(([k, l]) => `<label>${l}<input name="${k}" type="number" step="any" value="${pb[k]}"></label>`).join("") +
    Object.entries(pb.woods).map(([k, w]) => `<label>${esc(w.label)} per m³ (Rp)<input name="wood_${k}" type="number" step="any" value="${w.price_per_m3}"></label>`).join("");
}
$("#pb-save").addEventListener("click", async () => {
  const body = { woods: {} };
  $$("#pb-form input").forEach((i) => {
    if (i.name.startsWith("wood_")) body.woods[i.name.slice(5)] = +i.value; else body[i.name] = +i.value;
  });
  try {
    await api("/api/pricebook", { method: "PATCH", body: JSON.stringify(body) });
    $("#pb-status").textContent = "Saved. Draft quotes were re-priced.";
  } catch (e) { $("#pb-status").textContent = e.message; }
});

loadStatus();
loadSamples();

// Demo helpers for screenshots and links: ?demo=0..3 runs a sample, ?tab=ledger, ?sweater=1
(async () => {
  const u = new URLSearchParams(location.search);
  if (u.get("sweater") === "1") setSweater(true);
  if (u.has("demo")) {
    const { samples } = await api("/api/samples");
    const s = samples[+u.get("demo")] || samples[0];
    $("#message").value = s.text;
    $("#go").click();
  }
  const tab = u.get("tab");
  if (tab) { const b = document.querySelector('.tab[data-tab="' + tab + '"]'); if (b) b.click(); }
})();
