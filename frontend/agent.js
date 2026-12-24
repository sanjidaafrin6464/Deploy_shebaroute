"use strict";
// AI booking assistant: the patient says when/where/budget; the agent (server-side, with
// tools) finds a free slot and proposes it. Booking always goes through the normal form,
// where the patient enters their own details and confirms.
(() => {
  const el = id => document.getElementById(id);
  const tx = (en, bn) => (window.ShebaRoute ? window.ShebaRoute.tx(en, bn) : en);
  const spBn = name => (window.ShebaRoute && window.ShebaRoute.specialtyBn && window.ShebaRoute.specialtyBn[name]) || name;
  const state = { specialty: null, urgency: "", history: [], busy: false, mode: "voice" };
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
      // Server step lines name the specialty in English; show the Bangla name in the Bangla line.
      const names = (window.ShebaRoute && window.ShebaRoute.specialtyBn) || {};
      const bn = Object.keys(names).reduce((text, en) => text.split(en).join(names[en]), step.bn || step.en);
      list.append(bi("li", `agent-step agent-step-${step.kind}`, step.en, bn)); scroll();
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
        body: JSON.stringify({ message: text, history: state.history, specialty: state.specialty, urgency: state.urgency || "",
          reply_language: state.mode === "english" ? "en" : "bn" }),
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
      state.busy = false; el("agent-send").disabled = rec.busy; scroll();
    }
  }

  // ---- Three ways to ask: speak Bangla, type Bangla, type English (like the symptom page) ----
  const PLACEHOLDERS = {
    english: ["e.g. Saturday morning in Uttara, under 800 taka", "e.g. Saturday morning in Uttara, under 800 taka"],
    bangla: ["যেমন: শনিবার সকালে উত্তরায়, ৮০০ টাকার মধ্যে", "যেমন: শনিবার সকালে উত্তরায়, ৮০০ টাকার মধ্যে"],
    voice: ["Your words appear here. Check them, then press Send.", "আপনার কথা এখানে লেখা হবে। দেখে নিয়ে পাঠান চাপুন।"],
  };
  const rec = { recorder: null, stream: null, timer: null, busy: false, abort: null };
  function setMode(mode) {
    if (mode !== "voice") stopMic(true);
    state.mode = mode;
    document.querySelectorAll("[data-agent-mode]").forEach(b => b.setAttribute("aria-checked", String(b.dataset.agentMode === mode)));
    el("agent-voice").hidden = mode !== "voice";
    const input = el("agent-input"), [en, bn] = PLACEHOLDERS[mode];
    input.dataset.enPlaceholder = en; input.dataset.bnPlaceholder = bn; input.placeholder = tx(en, bn);
    input.lang = mode === "english" ? "en" : "bn";
  }
  function voiceStatus(en, bn) { const p = el("agent-voice-status"); p.dataset.en = en; p.dataset.bn = bn; p.textContent = tx(en, bn); }
  function micLabel(recording) {
    const mic = el("agent-mic");
    mic.classList.toggle("recording", recording);
    const [en, bn] = recording ? ["Stop recording", "রেকর্ড থামান"] : ["Start recording", "রেকর্ড শুরু করুন"];
    mic.dataset.enAriaLabel = en; mic.dataset.bnAriaLabel = bn; mic.setAttribute("aria-label", tx(en, bn));
  }
  function stopMic(discard = false) {
    clearInterval(rec.timer); rec.timer = null;
    if (discard) rec.discard = true;
    if (rec.recorder && rec.recorder.state !== "inactive") rec.recorder.stop();
    else if (rec.stream) { rec.stream.getTracks().forEach(t => t.stop()); rec.stream = null; }
    if (discard && rec.abort) rec.abort.abort();
    micLabel(false);
  }
  // Same speech pipeline as the symptom page: Bangla audio -> Whisper -> English text the patient checks.
  async function transcribe(file) {
    rec.busy = true; el("agent-mic").disabled = true; el("agent-send").disabled = true;
    voiceStatus("Listening to your recording…", "আপনার রেকর্ডিং শুনছি…");
    const controller = rec.abort = new AbortController();
    try {
      const form = new FormData(); form.append("file", file, file.name); form.append("purpose", "booking");
      let response = await fetch("/api/transcribe", { method: "POST", body: form, signal: controller.signal });
      let data = await response.json().catch(() => ({}));
      for (let tries = 0; response.status === 202 && data.job_id && tries < 150; tries++) {  // hosted speech runs as a job
        await sleep(2000);
        response = await fetch("/api/inference-jobs/" + encodeURIComponent(data.job_id), { cache: "no-store", signal: controller.signal });
        data = await response.json().catch(() => ({}));
      }
      if (!response.ok || typeof data.english_text !== "string" || !data.english_text.trim()) throw new Error(data?.error?.message || "");
      // Show the patient's own Bangla words when the speech service gives them (they can read and fix them);
      // the assistant understands Bangla, so they are sent as they are.
      const heard = typeof data.bangla_text === "string" && data.bangla_text.trim() ? data.bangla_text : data.english_text;
      el("agent-input").value = heard.trim().slice(0, 400);
      voiceStatus("Check what we understood, fix it if needed, then press Send.", "আমরা যা বুঝেছি দেখে নিন, দরকার হলে ঠিক করে পাঠান চাপুন।");
      el("agent-input").focus();
    } catch (error) {
      if (error.name === "AbortError") return;
      voiceStatus(error.message || "We couldn't understand the recording. Try again, or type instead.",
        "রেকর্ডিং বোঝা যায়নি। আবার বলুন, অথবা লিখে পাঠান।");
    } finally {
      rec.busy = false; rec.abort = null; el("agent-mic").disabled = false; el("agent-send").disabled = state.busy;
    }
  }
  async function startMic() {
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      voiceStatus("Recording isn't supported in this browser. Please type instead.", "এই ব্রাউজারে রেকর্ড করা যায় না। লিখে পাঠান।"); return;
    }
    if (window.ShebaRoute?.voiceConsent && !(await window.ShebaRoute.voiceConsent())) return;
    try {
      const stream = rec.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
      const mime = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"].find(t => MediaRecorder.isTypeSupported(t));
      const recorder = rec.recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
      const chunks = []; const start = Date.now(); rec.discard = false;
      recorder.addEventListener("dataavailable", e => { if (e.data.size) chunks.push(e.data); });
      recorder.addEventListener("stop", () => {
        stream.getTracks().forEach(t => t.stop()); rec.stream = null; rec.recorder = null;
        if (rec.discard) return;
        const type = recorder.mimeType || "audio/webm";
        const ext = type.includes("mp4") ? "m4a" : type.includes("ogg") ? "ogg" : "webm";
        const file = new File(chunks, `booking-request.${ext}`, { type });
        if (!file.size) { voiceStatus("The recording is empty. Please try again.", "রেকর্ডিং খালি। আবার চেষ্টা করুন।"); return; }
        transcribe(file);
      });
      recorder.start(1000); micLabel(true);
      voiceStatus("Recording… say when, where and your budget. Tap again to stop.", "রেকর্ড হচ্ছে… কখন, কোথায় ও কত টাকার মধ্যে বলুন। থামাতে আবার চাপুন।");
      rec.timer = setInterval(() => { if (Date.now() - start >= 30000) stopMic(); }, 250);  // booking requests are short
    } catch (error) {
      stopMic(true);
      voiceStatus(error.name === "NotAllowedError" ? "Microphone access was denied. Allow it, or type instead." : "We couldn't use your microphone. Please type instead.",
        error.name === "NotAllowedError" ? "মাইক্রোফোনের অনুমতি দেওয়া হয়নি। অনুমতি দিন, অথবা লিখে পাঠান।" : "মাইক্রোফোন ব্যবহার করা যাচ্ছে না। লিখে পাঠান।");
    }
  }
  el("agent-mic").addEventListener("click", () => {
    if (rec.busy) return;
    if (rec.recorder && rec.recorder.state === "recording") stopMic(); else startMic();
  });
  document.querySelectorAll("[data-agent-mode]").forEach(b => b.addEventListener("click", () => setMode(b.dataset.agentMode)));
  setMode("voice");

  el("open-agent").addEventListener("click", () => {
    const open = el("agent-panel").hidden;
    el("agent-panel").hidden = !open; el("open-agent").setAttribute("aria-expanded", String(open));
    if (!open) stopMic(true);
    if (open) { greet(); el("agent-input").focus(); }
  });
  el("agent-form").addEventListener("submit", event => { event.preventDefault(); send(el("agent-input").value); });
  el("agent-chips").addEventListener("click", event => {
    const chip = event.target.closest(".agent-chip");
    if (chip) send(state.mode === "english" ? chip.dataset.en : state.mode === "bangla" ? chip.dataset.bn : chip.textContent);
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
