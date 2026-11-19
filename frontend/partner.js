"use strict";
// Partner hospital inbox: booking requests from patients, with their consented symptom summary.
(() => {
  const el = id => document.getElementById(id);
  const tx = (en, bn) => (window.ShebaRoute ? window.ShebaRoute.tx(en, bn) : en);
  const spBn = name => (window.ShebaRoute && window.ShebaRoute.specialtyBn && window.ShebaRoute.specialtyBn[name]) || name;
  const bnDigits = s => String(s).replace(/[0-9]/g, d => "০১২৩৪৫৬৭৮৯"[d]);
  const dates = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Dhaka", weekday: "short", day: "numeric", month: "short" });
  const times = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Dhaka", hour: "numeric", minute: "2-digit", hour12: true });
  let code = "";      // kept in memory only; re-enter after a reload
  let last = null;

  function node(tag, text, className) { const n = document.createElement(tag); if (text != null) n.textContent = text; if (className) n.className = className; return n; }
  function bi(tag, en, bn, className) { const n = node(tag, null, className); n.dataset.en = en; n.dataset.bn = bn || en; n.textContent = tx(en, bn); return n; }
  function showError(en, bn) { const e = el("partner-error"); if (!en) { e.hidden = true; return; } e.textContent = tx(en, bn); e.hidden = false; }

  async function call(path, options = {}) {
    const response = await fetch(path, { ...options, headers: { "X-Partner-Code": code, ...(options.headers || {}) }, credentials: "same-origin", signal: AbortSignal.timeout(20000) });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) { const err = new Error(data.error?.message || "Request failed"); err.status = response.status; throw err; }
    return data;
  }

  const STATUS = {
    requested: ["New", "নতুন"], confirmed: ["Confirmed", "নিশ্চিত"],
    declined: ["Declined", "নেওয়া হয়নি"], cancelled: ["Cancelled by patient", "রোগী বাতিল করেছেন"],
  };

  function card(r, index) {
    const urgent = r.urgency === "urgent";
    const tile = node("article", null, `bn-tile partner-req status-${r.status}${urgent ? " is-urgent" : ""}`);
    tile.style.setProperty("--n", Math.min(index, 4));
    const top = node("div", null, "partner-req-top");
    const [sEn, sBn] = STATUS[r.status] || [r.status, r.status];
    top.append(bi("span", sEn, sBn, "partner-status"));
    if (urgent) top.append(bi("span", "Urgent", "জরুরি", "partner-urgent"));
    tile.append(top);
    const when = new Date(r.slot);
    tile.append(node("h3", r.patient_name), bi("p", `${dates.format(when)} · ${times.format(when)} · ${r.specialty}`, `${dates.format(when)} · ${times.format(when)} · ${spBn(r.specialty)}`, "partner-meta"));
    const phone = node("a", r.phone, "partner-phone"); phone.href = "tel:" + r.phone; tile.append(phone);
    if (r.shared_summary) {
      const box = node("div", null, "partner-summary");
      box.append(bi("span", "Patient’s summary (shared with consent)", "রোগীর সারাংশ (রোগীর সম্মতিতে)", "bn-tag"));
      if (r.summary_bn) box.append(node("p", r.summary_bn, "partner-summary-bn"));
      if (r.summary_en) box.append(node("p", r.summary_en, "partner-summary-en"));
      if (r.suggested_specialty) box.append(bi("p", `Suggested department: ${r.suggested_specialty}`, `প্রস্তাবিত বিভাগ: ${spBn(r.suggested_specialty)}`, "partner-dept"));
      tile.append(box);
    } else tile.append(bi("p", "No symptom summary shared.", "রোগী সারাংশ পাঠাননি।", "partner-none"));
    if (r.status === "requested") {
      const actions = node("div", null, "partner-actions");
      const yes = bi("button", "Confirm", "নিশ্চিত করুন", "start-link partner-confirm"); yes.type = "button";
      const no = bi("button", "Decline", "নিতে পারছি না", "partner-decline"); no.type = "button";
      yes.addEventListener("click", () => decide(r.appointment_id, "confirm", tile));
      no.addEventListener("click", () => decide(r.appointment_id, "decline", tile));
      actions.append(yes, no); tile.append(actions);
    }
    return tile;
  }

  function render(data) {
    last = data;
    const c = data.counts || {};
    const n = v => tx(String(v ?? 0), bnDigits(v ?? 0));
    el("count-new").textContent = n(c.new); el("count-urgent").textContent = n(c.urgent); el("count-confirmed").textContent = n(c.confirmed_week);
    // Urgent new requests first, then other new ones, then the rest (newest first).
    const rank = r => (r.status === "requested" ? (r.urgency === "urgent" ? 0 : 1) : 2);
    const items = [...data.requests].sort((a, b) => rank(a) - rank(b));
    el("partner-list").replaceChildren(...(items.length ? items.map(card) : [bi("p", "No requests yet. They appear here when patients book through ShebaRoute.", "এখনো কোনো অনুরোধ নেই। রোগীরা ShebaRoute থেকে সিরিয়াল নিলে এখানে দেখাবে।", "empty-note")]));
    el("partner-inbox").hidden = false;
  }

  async function load() {
    try { render(await call("/api/partner/requests")); showError(""); }
    catch (error) {
      if (error.status === 401) { code = ""; el("partner-inbox").hidden = true; showError("That access code isn’t right.", "অ্যাক্সেস কোড সঠিক নয়।"); }
      else showError(error.message);
    }
  }
  async function decide(id, decision, tile) {
    tile.querySelectorAll("button").forEach(b => (b.disabled = true));
    try { await call(`/api/partner/requests/${encodeURIComponent(id)}/${decision}`, { method: "POST" }); await load(); }
    catch (error) { showError(error.message); tile.querySelectorAll("button").forEach(b => (b.disabled = false)); }
  }

  el("partner-signin").addEventListener("submit", async event => {
    event.preventDefault();
    code = el("partner-code").value.trim(); el("partner-code").value = "";
    if (!code) return;
    await load();
    if (!el("partner-inbox").hidden) el("partner-inbox").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  });
  el("partner-refresh").addEventListener("click", load);
  document.addEventListener("shebaroute:lang", () => { if (last) render(last); });
})();
