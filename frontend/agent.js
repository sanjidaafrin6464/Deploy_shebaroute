"use strict";
// AI booking assistant: the patient says when/where/budget; the agent (server-side, with
// tools) finds a free slot and proposes it. Booking always goes through the normal form,
// where the patient enters their own details and confirms.
(() => {
  const el = id => document.getElementById(id);
  const tx = (en, bn) => (window.ShebaRoute ? window.ShebaRoute.tx(en, bn) : en);
  const spBn = name => (window.ShebaRoute && window.ShebaRoute.specialtyBn && window.ShebaRoute.specialtyBn[name]) || name;
  const state = { specialty: null, urgency: "", history: [], busy: false };
  const dates = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Dhaka", weekday: "short", day: "numeric", month: "short" });
  const times = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Dhaka", hour: "numeric", minute: "2-digit", hour12: true });
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

  function node(tag, className, text) { const n = document.createElement(tag); if (className) n.className = className; if (text != null) n.textContent = text; return n; }
  // Bilingual text that prefs.js switches when the language toggle is used.
  function bi(tag, className, en, bn) { const n = node(tag, className); n.dataset.en = en; n.dataset.bn = bn || en; n.textContent = tx(en, bn); return n; }
  function scroll() { const log = el("agent-log"); log.scrollTop = log.scrollHeight; }

  function greet() {
    const log = el("agent-log");
    if (log.childElementCount) return;
    const who = state.specialty ? [`I'll look for a ${state.specialty} doctor.`, `আমি ${spBn(state.specialty)} খুঁজব।`]
      : ["Tell me which kind of doctor, or get a suggestion above first.", "কোন ধরনের ডাক্তার চান বলুন, অথবা আগে উপরে পরামর্শ নিন।"];
    log.append(bi("p", "agent-msg agent-bot", `${who[0]} When and where would suit you, and is there a fee limit?`,
      `${who[1]} কখন ও কোথায় হলে সুবিধা, আর ফি কত টাকার মধ্যে?`));
  }

  function addUser(text) { el("agent-log").append(node("p", "agent-msg agent-user", text)); scroll(); }

  async function showSteps(steps) {
    if (!steps.length) return;
    const box = node("div", "agent-steps");
    box.append(bi("span", "agent-steps-title", "What the assistant did", "সহকারী যা করেছে"));
    const list = node("ol"); box.append(list); el("agent-log").append(box);
    for (const step of steps) {  // Shown one by one so the patient can follow the agent's work.
      await sleep(350);
      list.append(bi("li", `agent-step agent-step-${step.kind}`, step.en, step.bn)); scroll();
    }
  }

  function proposalCard(p) {
    const card = node("article", "agent-proposal");
    const when = new Date(p.slot);
    card.append(bi("span", "eyebrow", "Suggested appointment · Demo", "প্রস্তাবিত অ্যাপয়েন্টমেন্ট · ডেমো"),
      node("h4", null, p.doctor_name),
      bi("p", "agent-when", `${dates.format(when)}, ${times.format(when)} · Bangladesh time`, `${dates.format(when)}, ${times.format(when)} · বাংলাদেশ সময়`),
      bi("p", null, `${p.specialty} · ${p.years} years · ৳${p.fee_taka}`, `${spBn(p.specialty)} · ${p.years} বছর · ৳${p.fee_taka}`),
      node("p", "agent-chamber", `${p.chamber} · ${p.area}`));
    const actions = node("div", "agent-actions");
    const book = bi("button", "appointment-action", "Review and confirm ↗", "দেখে নিশ্চিত করুন ↗"); book.type = "button";
    book.addEventListener("click", () => window.ShebaBooking && window.ShebaBooking.open(p.doctor_id, p.slot));
    const other = bi("button", "secondary-action", "Show another option", "অন্য বিকল্প দেখান"); other.type = "button";
    other.addEventListener("click", () => send(tx("Show me another option, a different doctor or time.", "অন্য বিকল্প দেখান, অন্য ডাক্তার বা সময়।")));
    actions.append(book, other); card.append(actions);
    return card;
  }

  async function send(text) {
    text = (text || "").trim();
    if (!text || state.busy) return;
    state.busy = true; el("agent-send").disabled = true; el("agent-error").hidden = true;
    addUser(text); el("agent-input").value = ""; el("agent-chips").hidden = true;
    const thinking = bi("p", "agent-msg agent-bot agent-thinking", "Searching doctors and free slots…", "ডাক্তার ও খালি সময় খুঁজছি…");
    el("agent-log").append(thinking); scroll();
    try {
      const response = await fetch("/api/agent/booking", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text, history: state.history, specialty: state.specialty, urgency: state.urgency || "" }),
        signal: AbortSignal.timeout(60000) });
      const data = await response.json();
      if (!response.ok) throw new Error(data?.error?.message || data?.detail?.[0]?.msg || "The assistant isn't available.");
      thinking.remove();
      await showSteps(data.steps || []);
      const reply = bi("p", `agent-msg agent-bot${data.status === "urgent" ? " agent-urgent" : ""}`, data.reply_en, data.reply_bn);
      el("agent-log").append(reply);
      if (data.proposal) el("agent-log").append(proposalCard(data.proposal));
      // Only plain text goes back as history: never tool data or the proposal.
      state.history.push({ role: "user", content: text }, { role: "assistant", content: data.reply_en || "" });
      state.history = state.history.slice(-8);
    } catch (error) {
      thinking.remove();
      el("agent-error").textContent = tx(`${error.message || "Something went wrong."} You can also choose a doctor yourself under "Book a doctor".`,
        "কিছু সমস্যা হয়েছে। \"ডাক্তারের সিরিয়াল নিন\" থেকে নিজেও ডাক্তার বেছে নিতে পারেন।");
      el("agent-error").hidden = false;
    } finally {
      state.busy = false; el("agent-send").disabled = false; scroll();
    }
  }

  el("open-agent").addEventListener("click", () => {
    const open = el("agent-panel").hidden;
    el("agent-panel").hidden = !open; el("open-agent").setAttribute("aria-expanded", String(open));
    if (open) { greet(); el("agent-input").focus(); }
  });
  el("agent-form").addEventListener("submit", event => { event.preventDefault(); send(el("agent-input").value); });
  el("agent-chips").addEventListener("click", event => {
    const chip = event.target.closest(".agent-chip");
    if (chip) send(chip.textContent);
  });
  document.addEventListener("careroute:prediction", event => {
    state.specialty = event.detail.specialty || null;
    state.urgency = (event.detail.summary && event.detail.summary.urgency) || "";
    state.history = []; el("agent-log").replaceChildren(); el("agent-chips").hidden = false;
    if (!el("agent-panel").hidden) greet();
  });
  document.addEventListener("careroute:prediction-cleared", () => {
    state.specialty = null; state.urgency = ""; state.history = []; el("agent-log").replaceChildren();
  });
})();
