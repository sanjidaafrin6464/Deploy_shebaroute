"use strict";
// Simulated button phone for the call agent. Each turn sends one key, one recording or one typed
// line, then plays the reply: a recorded clip where one exists, else the browser's Bangla voice.
(() => {
  const el = id => document.getElementById(id);
  const tx = (en, bn) => (window.ShebaRoute ? window.ShebaRoute.tx(en, bn) : en);
  const say = (node, en, bn) => { node.dataset.en = en; node.dataset.bn = bn; node.textContent = tx(en, bn); return node; };
  const bnNumber = n => String(n).replace(/\d/g, d => "০১২৩৪৫৬৭৮৯"[d]);
  const MAX_RECORDING_MS = 30000;

  const call = { on: false, token: "", expects: "none", keys: [], busy: false, started: 0, timer: 0, generation: 0 };
  const mic = { stream: null, recorder: null, timer: 0, discard: false, starting: false };

  // ---- Keypad ----
  for (const key of ["1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "#"]) {
    const button = document.createElement("button");
    button.type = "button"; button.textContent = key; button.dataset.key = key; button.disabled = true;
    button.addEventListener("click", () => sendTurn({ digit: key }, key));
    el("keypad").append(button);
  }

  // ---- Voice out ----
  let playback = 0, audio = null;
  function hush() { playback += 1; audio?.pause(); audio = null; window.speechSynthesis?.cancel(); }
  const bangla = () => window.speechSynthesis?.getVoices().find(v => v.lang.toLowerCase().startsWith("bn"));
  function playClip(url) {
    return new Promise(done => { audio = new Audio(url); audio.onended = audio.onerror = audio.onpause = done; audio.play().catch(done); });
  }
  function speak(text, voice) {
    return new Promise(done => {
      const line = new SpeechSynthesisUtterance(text);
      line.voice = voice; line.lang = voice.lang; line.rate = .95; line.onend = line.onerror = done;
      window.speechSynthesis.speak(line);
    });
  }
  async function play(parts) {
    hush(); const mine = playback;
    for (const part of parts) if (part.audio) new Audio(part.audio).preload = "auto";  // no pause between clips
    for (const part of parts) {
      if (mine !== playback || !el("sound-on").checked) return;
      const voice = bangla();
      if (part.audio) await playClip(part.audio);
      else if (voice) await speak(part.bn, voice);
    }
  }
  el("sound-on").addEventListener("change", () => { if (!el("sound-on").checked) hush(); });

  // ---- Screen ----
  function controls() {
    const ready = call.on && !call.busy, words = ready && call.expects === "speech", recording = Boolean(mic.recorder);
    el("call-button").disabled = call.on || call.busy;
    el("hangup-button").disabled = !call.on;
    el("speak-button").disabled = !words || mic.starting;
    el("type-input").disabled = el("type-send").disabled = !words || recording;
    document.querySelectorAll("#call-examples button").forEach(b => { b.disabled = !words || recording; });
    el("keypad").querySelectorAll("button").forEach(b => {
      b.disabled = !ready || recording || call.expects === "none";
      b.classList.toggle("wanted", ready && call.keys.includes(b.dataset.key));
    });
    el("caller-phone").disabled = call.on;
    if (call.busy) say(el("phone-hint"), "One moment…", "একটু অপেক্ষা করুন…");
    else if (words) say(el("phone-hint"), recording ? "Recording… press Speak again to send" : "Press Speak and talk", recording ? "রেকর্ড হচ্ছে… পাঠাতে আবার চাপুন" : "কথা বলুন চেপে বলুন");
    else if (ready && call.keys.length) say(el("phone-hint"), "Press " + call.keys.join(" or "), call.keys.map(bnNumber).join(" বা ") + " চাপুন");
    else say(el("phone-hint"), "", "");
  }
  function error(en, bn) { const box = el("call-error"); box.hidden = !en; say(box, en || "", bn || en || ""); }
  function line(who, en, bn, alert) {
    const item = document.createElement("li"); item.className = who + (alert ? " alert" : "");
    const main = document.createElement("span"); main.lang = "bn"; main.textContent = bn || en; item.append(main);
    if (bn && en && bn !== en) { const small = document.createElement("small"); small.lang = "en"; small.textContent = en; item.append(small); }
    el("transcript").append(item);
    return item;
  }
  const TOOLS = {
    confirm: ["Read back the symptom", "উপসর্গ শুনিয়ে নিশ্চিত করেছে"], ask_danger_signs: ["Asked the danger sign question", "বিপদচিহ্নের প্রশ্ন করেছে"],
    classify: ["Asked the specialty model", "বিশেষজ্ঞ বাছাইয়ের মডেল চালিয়েছে"], ask_followup: ["Asked a separating question", "আলাদা করার প্রশ্ন করেছে"],
    find_hospital: ["Looked for the nearest chamber", "কাছের চেম্বার খুঁজেছে"], refer_general: ["No specialty was clear: chose a general doctor", "কোনো বিভাগ স্পষ্ট নয়: সাধারণ ডাক্তার বেছেছে"], get_slots: ["Checked free times", "খালি সময় দেখেছে"],
    book: ["Made the booking request", "বুকিংয়ের অনুরোধ করেছে"], send_sms: ["Prepared the SMS", "এসএমএস তৈরি করেছে"],
    handoff_human: ["Handed over to a person", "মানুষের কাছে দিয়েছে"], escalate_999: ["Sent to 999", "৯৯৯-এ পাঠিয়েছে"],
  };
  const DECIDED = { llm: ["AI planner", "এআই"], rules: ["rules", "নিয়ম"], rules_fallback: ["rules, AI unavailable", "নিয়ম, এআই পাওয়া যায়নি"], policy: ["only allowed step", "একমাত্র অনুমোদিত ধাপ"] };
  const REASONS = {
    not_understood: ["the words were not recognised twice", "দুইবার কথা বোঝা যায়নি"], low_confidence: ["the specialty model was not sure enough", "মডেল যথেষ্ট নিশ্চিত নয়"],
    unrelated_specialties: ["two unrelated specialties were too close", "দুটি আলাদা বিভাগ প্রায় সমান"], no_suitable_slot: ["no other free time to offer", "আর কোনো খালি সময় নেই"],
    service_unavailable: ["the specialty model did not answer", "বিশেষজ্ঞ বাছাইয়ের মডেল সাড়া দেয়নি"], speech_unavailable: ["the speech service did not answer", "কথা লেখার সেবা সাড়া দেয়নি"],
    gpu_quota: ["the Hugging Face Space used up its daily GPU limit", "হাগিং ফেস স্পেসের দৈনিক জিপিইউ সীমা শেষ"],
    turn_limit: ["the call reached 8 turns", "কল ৮ ধাপে পৌঁছেছে"], time_limit: ["the call reached 5 minutes", "কল ৫ মিনিটে পৌঁছেছে"], caller_needs_person: ["the AI planner asked for a person", "এআই একজন মানুষ চেয়েছে"],
  };
  function steps(trace) {
    for (const event of trace) {
      let text = null;
      if (event.event === "tool") { const t = event.tool === "find_hospital" && call.expects === "speech" ? ["Chose the specialty and asked for the area", "বিশেষজ্ঞ ঠিক করে এলাকা জানতে চেয়েছে"] : TOOLS[event.tool], d = DECIDED[event.decided_by]; text = [`${t[0]} (${d[0]})`, `${t[1]} (${d[1]})`]; }
      else if (event.event === "scores") { const top = event.top.map(([name, score]) => `${name} ${Math.round(score * 100)}%`).join(", "); text = ["Model scores: " + top, "মডেলের স্কোর: " + top]; }
      else if (event.event === "urgent_rule") text = ["Urgent rule: " + event.reasons.join(" "), "জরুরি নিয়ম মিলেছে"];
      else if (event.event === "outcome") text = ["Call result: " + [event.outcome, event.reason].filter(Boolean).join(", "), "কলের ফল: " + event.outcome];
      if (text) el("steps").append(say(document.createElement("li"), ...text));
    }
  }
  function show(reply) {
    Object.assign(call, { token: reply.call_token, expects: reply.expects, keys: reply.keys });
    const en = reply.say.map(p => p.en).join(" "), bn = reply.say.map(p => p.bn).join(" "), urgent = reply.outcome === "urgent";
    // The caller's own words as the agent understood them (shown after a recording).
    const heard = reply.trace.find(e => e.event === "caller" && !e.key);
    if (heard && call.voice) line("caller", heard.english, heard.bangla);
    say(el("phone-line"), en, bn);
    document.querySelector(".phone").classList.toggle("urgent", urgent);
    line("agent", en, bn, urgent); steps(reply.trace);
    if (reply.sms.length) {
      el("sms-box").hidden = false;
      for (const sms of reply.sms) {
        const box = document.createElement("div"); box.className = "sms";
        const due = sms.send_at ? sms.send_at.slice(0, 16).replace("T", " ") : "";
        box.append(say(document.createElement("strong"), sms.kind === "reminder" ? `Reminder, due ${due}` : "Confirmation", sms.kind === "reminder" ? `মনে করিয়ে দেওয়া, ${bnNumber(due)}` : "নিশ্চিতকরণ"));
        const text = document.createElement("p"); text.lang = "bn"; text.textContent = sms.text; box.append(text); el("sms-list").append(box);
      }
    }
    play(reply.say);
    if (reply.expects === "none") ended();
    const why = reply.outcome === "handoff" && REASONS[reply.outcome_reason];
    if (why) say(el("phone-hint"), "Why: " + why[0], "কারণ: " + why[1]);
  }
  function ended() {
    call.on = false; call.expects = "none"; call.keys = []; clearInterval(call.timer);
    say(el("phone-state"), "Call ended", "কল শেষ"); controls();
  }

  // ---- Calls to the server ----
  async function request(url, options) {
    const reply = await fetch(url, { method: "POST", signal: AbortSignal.timeout(150000), ...options });
    const data = await reply.json().catch(() => ({}));
    if (!reply.ok) throw Object.assign(new Error(data.error?.message || "The call could not continue. Please try again."), { shown: true, over: ["invalid_call", "call_expired"].includes(data.error?.code) });
    return data;
  }
  async function exchange(work, bubble) {
    const mine = call.generation;
    call.busy = true; error(""); controls();
    try {
      const reply = await work();
      if (mine === call.generation) { call.busy = false; show(reply); }
    } catch (problem) {
      if (mine !== call.generation) return;
      bubble?.remove();  // it never reached the agent, so do not show it as said
      if (problem.over) {
        error("This call was cut off. Please press Call to start again.", "কলটি কেটে গেছে। আবার কল করুন বোতাম চাপুন।");
        call.generation += 1; call.busy = false; ended(); return;
      }
      error(problem.shown ? problem.message : "No connection. Check the internet and try again.", problem.shown ? "কলটি এগোনো যায়নি। আবার চেষ্টা করুন।" : "সংযোগ নেই। ইন্টারনেট দেখে আবার চেষ্টা করুন।");
      if (!call.token) ended();
    } finally {
      if (mine === call.generation) { call.busy = false; controls(); }
    }
  }
  function sendTurn(fields, shown) {
    if (!call.on || call.busy) return;
    hush(); call.voice = Boolean(fields.file);
    const bubble = shown ? line("caller", "", shown) : null;
    const body = new FormData(); body.append("call_token", call.token);
    for (const [name, value] of Object.entries(fields)) body.append(name, value);
    return exchange(() => request("/api/voice/turn", { body }), bubble);
  }

  el("call-button").addEventListener("click", () => {
    hush(); call.generation += 1;
    Object.assign(call, { on: true, token: "", expects: "none", keys: [], started: Date.now() });
    for (const id of ["transcript", "steps", "sms-list"]) el(id).replaceChildren();
    el("sms-box").hidden = true; document.querySelector(".phone").classList.remove("urgent");
    say(el("phone-state"), "On call", "কল চলছে"); el("phone-time").textContent = "0:00";
    clearInterval(call.timer);
    call.timer = setInterval(() => { const s = Math.floor((Date.now() - call.started) / 1000); el("phone-time").textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; }, 500);
    exchange(() => request("/api/voice/start", { headers: { "Content-Type": "application/json" }, body: JSON.stringify({ phone: el("caller-phone").value }) }));
  });
  function hangUp() {
    if (!call.on) return;
    stopMic(true); hush(); call.generation += 1; call.busy = false;
    if (call.token) fetch("/api/voice/end", { method: "POST", keepalive: true, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ call_token: call.token }) }).catch(() => {});
    ended();
  }
  el("hangup-button").addEventListener("click", hangUp);
  window.addEventListener("pagehide", hangUp);

  function typed(text) { if (text) { el("type-input").value = ""; sendTurn({ text }, text); } }
  el("type-form").addEventListener("submit", event => { event.preventDefault(); typed(el("type-input").value.trim()); });
  document.querySelectorAll("#call-examples button").forEach(b => b.addEventListener("click", () => typed(b.dataset.say)));

  // ---- Voice in ----
  function stopMic(discard = false) {
    mic.discard = discard; clearTimeout(mic.timer);
    if (mic.recorder?.state === "recording") mic.recorder.stop();
  }
  async function startMic() {
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      error("Recording isn't supported in this browser. Please type instead.", "এই ব্রাউজারে রেকর্ড করা যায় না। লিখে পাঠান।"); return;
    }
    hush(); error(""); mic.starting = true; controls(); const mine = call.generation;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
      if (mine !== call.generation) { stream.getTracks().forEach(t => t.stop()); return; }
      const mime = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"].find(t => MediaRecorder.isTypeSupported(t));
      const recorder = mic.recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined), chunks = [];
      mic.discard = false;
      recorder.addEventListener("dataavailable", e => { if (e.data.size) chunks.push(e.data); });
      recorder.addEventListener("stop", () => {
        stream.getTracks().forEach(t => t.stop()); mic.recorder = null; el("speak-button").classList.remove("recording"); controls();
        if (mic.discard || mine !== call.generation) return;
        const type = recorder.mimeType || "audio/webm", ext = type.includes("mp4") ? "m4a" : type.includes("ogg") ? "ogg" : "webm";
        sendTurn({ file: new File(chunks, `call.${ext}`, { type }) });
      });
      recorder.start(1000); el("speak-button").classList.add("recording");
      mic.timer = setTimeout(() => stopMic(), MAX_RECORDING_MS);
    } catch (problem) {
      const denied = problem.name === "NotAllowedError";
      error(denied ? "Microphone access was denied. Allow it, or type instead." : "We couldn't use your microphone. Please type instead.",
        denied ? "মাইক্রোফোনের অনুমতি দেওয়া হয়নি। অনুমতি দিন, অথবা লিখে পাঠান।" : "মাইক্রোফোন ব্যবহার করা যাচ্ছে না। লিখে পাঠান।");
    } finally { mic.starting = false; controls(); }
  }
  el("speak-button").addEventListener("click", () => { if (mic.recorder) stopMic(); else startMic(); });
  window.speechSynthesis?.getVoices(); // some browsers load the voice list on first use
  document.addEventListener("shebaroute:lang", controls);
  controls();
})();
