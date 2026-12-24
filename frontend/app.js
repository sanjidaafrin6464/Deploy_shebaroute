"use strict";
const $ = id => document.getElementById(id);
// Language: English is the fallback; Bangla comes from prefs.js when the page is in Bangla.
const tx = (en, bn) => (window.ShebaRoute ? window.ShebaRoute.tx(en, bn) : en);
// Set text and remember both languages, so the language toggle can swap it later.
function say(target, en, bn) { const el = typeof target === "string" ? $(target) : target; el.dataset.en = en; el.dataset.bn = bn || en; el.textContent = tx(en, bn); return el; }
const SPECIALTY_BN = (window.ShebaRoute && window.ShebaRoute.specialtyBn) || {};
const REASON_BN = {
  "Chest pain or pressure can be a heart emergency.": "বুকে ব্যথা বা চাপ হৃদরোগের জরুরি লক্ষণ হতে পারে।",
  "Trouble breathing needs urgent care.": "শ্বাসকষ্ট হলে দ্রুত চিকিৎসা দরকার।",
  "Sudden weakness, numbness, face drooping or slurred speech can be a stroke.": "হঠাৎ দুর্বলতা, অবশ ভাব, মুখ বেঁকে যাওয়া বা কথা জড়িয়ে যাওয়া স্ট্রোকের লক্ষণ হতে পারে।",
  "Fainting, seizures or loss of consciousness need urgent care.": "অজ্ঞান হওয়া বা খিঁচুনি হলে দ্রুত চিকিৎসা দরকার।",
  "Vomiting or passing blood needs urgent care.": "রক্তবমি বা পায়খানার সাথে রক্ত গেলে দ্রুত চিকিৎসা দরকার।",
  "Coughing up blood needs urgent care.": "কাশির সাথে রক্ত গেলে দ্রুত চিকিৎসা দরকার।",
  "Thoughts of self-harm need help right now.": "নিজের ক্ষতি করার চিন্তা এলে এখনই সাহায্য নিন।",
  "Possible poisoning or overdose needs urgent care.": "বিষক্রিয়া বা অতিরিক্ত ওষুধ খেলে দ্রুত চিকিৎসা দরকার।",
  "The model ranked Emergency Medicine first for this description.": "এই বর্ণনায় মডেল জরুরি বিভাগকে প্রথমে রেখেছে।",
  "The model rated this description as possibly urgent.": "মডেলের মতে এই বর্ণনাটি জরুরি হতে পারে।",
};
const state = { mode: "voice", busy: false, health: null, request: null, generation: 0,
  audio: null, micPending: false, recorder: null, stream: null, timer: null, recordGeneration: 0 };

function showError(en, bn) { if (!en) { $("error").textContent = ""; $("error").hidden = true; return; } say("error", en, bn); $("error").hidden = false; }
function clearResults() { state.careGuide = null; state.careGeneration = (state.careGeneration || 0) + 1; $("care-guide").hidden = true; $("care-guide").replaceChildren(); $("results").hidden = true; $("result-cards").replaceChildren(); $("result-alert").hidden = true; $("result-guidance").hidden = true; document.dispatchEvent(new Event("careroute:prediction-cleared")); }
function resetReview() { state.readbackGeneration = (state.readbackGeneration || 0) + 1; $("readback").hidden = true; $("readback-text").textContent = ""; $("review-section").hidden = true; $("review-input").value = ""; $("translation-confirmed").checked = false; clearResults(); }
function serviceReady(name) {
  // Translation also works through the LLM translator (M2M100 is then only the backup).
  if (name === "text_translation" && state.health?.llm_translation?.status === "ready") return true;
  return state.health?.models?.[name]?.status === "ready";
}
function englishText() { return (state.mode === "english" ? $("english-input").value : $("review-input").value).trim(); }
function recording() { return state.recorder?.state === "recording"; }
function syncControls() {
  const valid = englishText().length > 10 && (state.mode === "english" || $("translation-confirmed").checked);
  $("predict-button").disabled = state.busy || state.micPending || recording() || !valid || !serviceReady("classifier");
  // Say why the button can't be pressed, instead of leaving a grey button that looks broken.
  const hint = $("predict-hint");
  if (hint) {
    let why = null;
    if (!state.busy && state.health && !serviceReady("classifier")) why = ["The specialty model isn't running on this server yet.", "এই সার্ভারে এখনো বিশেষজ্ঞ মডেল চালু হয়নি।"];
    else if (!state.busy && state.mode === "english" && englishText().length > 0 && englishText().length <= 10) why = ["Write a little more: what you feel and since when.", "আরেকটু লিখুন: কী অনুভব করছেন আর কবে থেকে।"];
    if (why) say(hint, why[0], why[1]);
    hint.hidden = !why;
  }
  $("translate-text").disabled = state.busy || $("bangla-input").value.trim().length < 3 || !serviceReady("text_translation");
  $("transcribe-audio").disabled = state.busy || recording() || !state.audio || !serviceReady("speech");
  $("record-button").disabled = state.busy || state.micPending;
  $("english-count").textContent = `${$("english-input").value.length.toLocaleString()} / 2,000`;
}
function setBusy(value, text = "Working…", bn = "কাজ চলছে…") {
  state.busy = value; $("activity").hidden = !value; say("activity-text", text, bn); syncControls();
}
function cancelRequest() { state.generation++; state.request?.abort(); state.request = null; setBusy(false); }
function stopTracks() { state.stream?.getTracks().forEach(track => track.stop()); state.stream = null; clearInterval(state.timer); state.timer = null; }
function stopRecording(discard = false) {
  if (discard) state.recordGeneration++;
  if (recording()) state.recorder.stop();
  stopTracks(); $("record-button").classList.remove("recording");
  $("record-button").setAttribute("aria-label", tx("Start recording Bangla symptoms", "বাংলায় সমস্যার কথা রেকর্ড করুন"));
  say("record-label", "Tap to start recording", "রেকর্ড শুরু করতে চাপুন");
  say("record-time", "Up to 60 seconds · Microphone permission required", "সর্বোচ্চ ৬০ সেকেন্ড · মাইক্রোফোনের অনুমতি লাগবে");
  syncControls();
}
function switchMode(mode) {
  if (mode === state.mode) return;
  cancelRequest(); stopRecording(true); state.audio = null; state.mode = mode; showError(""); resetReview();
  document.querySelectorAll("[data-mode]").forEach(button => {
    const selected = button.dataset.mode === mode;
    button.setAttribute("aria-selected", String(selected)); button.tabIndex = selected ? 0 : -1;
    $(`panel-${button.dataset.mode}`).hidden = !selected;
  });
  syncControls();
}
document.querySelectorAll("[data-mode]").forEach((button, index, buttons) => {
  button.addEventListener("click", () => switchMode(button.dataset.mode));
  button.tabIndex = button.dataset.mode === state.mode ? 0 : -1;
  button.addEventListener("keydown", event => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    let next = event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1 : (index + (event.key === "ArrowRight" ? 1 : -1) + buttons.length) % buttons.length;
    switchMode(buttons[next].dataset.mode); buttons[next].focus();
  });
});

async function api(path, options, message, messageBn) {
  cancelRequest(); const generation = state.generation; const controller = new AbortController(); state.request = controller;
  let timedOut = false;
  const timeout = setTimeout(() => { timedOut = true; controller.abort(); }, 600000);
  showError(""); setBusy(true, message, messageBn);
  try {
    let response = await fetch(path, { ...options, signal: controller.signal });
    let data = await response.json().catch(() => ({}));
    // Hosted CPU speech can outlast a Vercel request. Poll short requests instead.
    if (response.status === 202 && data.job_id) {
      const jobId = data.job_id;
      do {
        await new Promise((resolve, reject) => {
          if (controller.signal.aborted) { reject(new DOMException("Aborted", "AbortError")); return; }
          const abort = () => { clearTimeout(timer); reject(new DOMException("Aborted", "AbortError")); };
          const timer = setTimeout(() => { controller.signal.removeEventListener("abort", abort); resolve(); }, 2000);
          controller.signal.addEventListener("abort", abort, { once: true });
        });
        response = await fetch("/api/inference-jobs/" + encodeURIComponent(jobId), { cache: "no-store", signal: controller.signal });
        data = await response.json().catch(() => ({}));
      } while (response.status === 202);
    }
    if (!response.ok) throw new Error(data.error?.message || "GENERIC");
    if (generation !== state.generation) return null;
    return data;
  } catch (error) {
    if (generation === state.generation && (error.name !== "AbortError" || timedOut)) {
      if (timedOut) showError("This is taking longer than expected. Please wait and try again.", "বেশি সময় লাগছে। একটু অপেক্ষা করে আবার চেষ্টা করুন।");
      else if (error.message === "Failed to fetch") showError("We could not reach the server. Check your connection.", "সার্ভারে পৌঁছানো যাচ্ছে না। ইন্টারনেট সংযোগ দেখুন।");
      else if (error.message === "GENERIC") showError("Something went wrong. Please try again.", "কিছু একটা সমস্যা হয়েছে। আবার চেষ্টা করুন।");
      else showError(error.message);
    }
    return null;
  } finally {
    clearTimeout(timeout);
    if (generation === state.generation) { state.request = null; setBusy(false); }
  }
}
function showTranslation(data) {
  if (!data || typeof data.english_text !== "string") return;
  $("translation-hints").replaceChildren(...(data.review_hints || []).map(text => { const li = document.createElement("li"); li.textContent = text; return li; }));
  $("review-input").value = data.english_text; $("translation-confirmed").checked = false;
  $("review-section").hidden = false; clearResults(); syncControls();
  if (serviceReady("text_translation")) readBack(data.english_text);
  else { $("readback").hidden = true; $("english-review").open = true; $("review-input").focus(); }
}
// Say the understood English back in Bangla, so people who don't read English can confirm with one tap.
async function readBack(english) {
  const generation = state.readbackGeneration = (state.readbackGeneration || 0) + 1;
  $("english-review").open = false; $("readback").hidden = false;
  say("readback-text", "Understanding…", "বুঝে নিচ্ছি…"); $("readback-yes").disabled = true;
  try {
    const response = await fetch("/api/readback", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ english_text: english }), signal: AbortSignal.timeout(280000) });
    const data = await response.json().catch(() => ({}));
    if (generation !== state.readbackGeneration) return;
    if (!response.ok || typeof data.bangla_text !== "string") throw new Error();
    // The read-back is Bangla in both languages; English readers can open "Show English".
    say("readback-text", data.bangla_text, data.bangla_text); $("readback-yes").disabled = false; $("readback-yes").focus();
  } catch {
    if (generation !== state.readbackGeneration) return;
    $("readback").hidden = true; $("english-review").open = true; $("review-input").focus();
  }
}
$("readback-yes").addEventListener("click", () => {
  $("translation-confirmed").checked = true; syncControls();
  if (!$("predict-button").disabled) $("predict-button").click();
  else if (!serviceReady("classifier")) showError("The specialty service isn't ready yet. Try again in a moment.", "ডাক্তার খোঁজার সেবা এখনো প্রস্তুত নয়। একটু পরে আবার চাপুন।");
});
$("readback-again").addEventListener("click", () => {
  resetReview(); syncControls();
  (state.mode === "voice" ? $("record-button") : $("bangla-input")).focus();
});
$("translate-text").addEventListener("click", async () => {
  resetReview(); showTranslation(await api("/api/translate", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ bangla_text: $("bangla-input").value }) }, "Understanding your Bangla description…", "আপনার লেখা বুঝে নিচ্ছি…"));
});
$("transcribe-audio").addEventListener("click", async () => {
  if (!state.audio) return;
  resetReview();
  const recording = new FormData(); recording.append("file", state.audio, state.audio.name || "recording.webm");
  showTranslation(await api("/api/transcribe", { method: "POST", body: recording }, "Listening to your recording. Please wait…", "আপনার রেকর্ডিং শুনছি। একটু অপেক্ষা করুন…"));
});
$("english-input").addEventListener("input", () => { cancelRequest(); clearResults(); showError(""); syncControls(); });
$("bangla-input").addEventListener("input", () => { cancelRequest(); resetReview(); showError(""); syncControls(); });
$("review-input").addEventListener("input", () => { cancelRequest(); state.readbackGeneration = (state.readbackGeneration || 0) + 1; $("readback").hidden = true; $("translation-confirmed").checked = false; clearResults(); showError(""); syncControls(); });
$("translation-confirmed").addEventListener("change", syncControls);

function keepRecording(file) {
  if (file.size === 0) return showError("The recording is empty. Please record again.", "রেকর্ডিং খালি। আবার রেকর্ড করুন।");
  if (file.size > 15 * 1024 * 1024) return showError("The recording is too large. Record a shorter description.", "রেকর্ডিং অনেক বড়। ছোট করে আবার বলুন।");
  cancelRequest(); resetReview(); showError("");
  state.audio = file;
  say("recording-status", "Recording ready. Send it, or record again to replace it.", "রেকর্ডিং তৈরি। পাঠান, অথবা আবার রেকর্ড করুন।");
  syncControls();
}
$("record-button").addEventListener("click", async () => {
  if (recording()) { stopRecording(); return; }
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    showError("Recording isn't supported in this browser. Choose Type Bangla instead.", "এই ব্রাউজারে রেকর্ড করা যাচ্ছে না। বাংলায় লিখুন বেছে নিন।"); return;
  }
  if (window.ShebaRoute?.voiceConsent && !(await window.ShebaRoute.voiceConsent())) return;
  showError(""); state.micPending = true; syncControls(); const generation = ++state.recordGeneration;
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
    if (generation !== state.recordGeneration || state.mode !== "voice") { stream.getTracks().forEach(track => track.stop()); return; }
    state.audio = null; state.stream = stream;
    const mime = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"].find(type => MediaRecorder.isTypeSupported(type));
    const recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
    state.recorder = recorder; const chunks = []; const start = Date.now();
    recorder.addEventListener("dataavailable", event => { if (event.data.size) chunks.push(event.data); });
    recorder.addEventListener("stop", () => {
      stopTracks();
      if (generation !== state.recordGeneration) return;
      const actualMime = recorder.mimeType || "audio/webm";
      const extension = actualMime.includes("mp4") ? "m4a" : actualMime.includes("ogg") ? "ogg" : "webm";
      keepRecording(new File(chunks, `bangla-symptoms.${extension}`, { type: actualMime }));
    });
    recorder.addEventListener("error", () => { stopRecording(true); showError("The recording failed. Please try again or type in Bangla.", "রেকর্ডিং হয়নি। আবার চেষ্টা করুন বা বাংলায় লিখুন।"); });
    recorder.start(1000); say("recording-status", "Recording. Speak clearly, one symptom at a time.", "রেকর্ড হচ্ছে। পরিষ্কার করে, একটা একটা করে বলুন।"); resetReview(); $("record-button").classList.add("recording");
    $("record-button").setAttribute("aria-label", tx("Stop recording", "রেকর্ড থামান")); say("record-label", "Recording… tap to stop", "রেকর্ড হচ্ছে… থামাতে চাপুন");
    state.timer = setInterval(() => {
      const seconds = Math.floor((Date.now() - start) / 1000);
      $("record-time").textContent = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")} / 1:00`;
      if (seconds >= 60) stopRecording();
    }, 250); syncControls();
  } catch (error) {
    stopTracks();
    if (error.name === "NotAllowedError") showError("Microphone access was denied. Allow it in your browser settings, or choose Type Bangla.", "মাইক্রোফোনের অনুমতি দেওয়া হয়নি। ব্রাউজার সেটিংসে অনুমতি দিন, অথবা বাংলায় লিখুন।");
    else showError("We could not use your microphone. Check it, or choose Type Bangla.", "মাইক্রোফোন ব্যবহার করা যাচ্ছে না। পরীক্ষা করুন, অথবা বাংলায় লিখুন।");
  } finally { state.micPending = false; syncControls(); }
});

const sp = name => tx(name, SPECIALTY_BN[name]);
function renderGuidance(data) {
  const urgent = data.urgent || {}; const level = urgent.level;
  $("result-alert").hidden = !level; $("result-alert").className = `result-alert${level === "urgent" ? " urgent" : ""}`;
  say("result-alert-title", level === "urgent" ? "Possible emergency" : "Watch for warning signs", level === "urgent" ? "জরুরি অবস্থা হতে পারে" : "বিপদের লক্ষণ খেয়াল রাখুন");
  const messageBn = level === "urgent"
    ? "জরুরি চিকিৎসা লাগতে পারে। উপসর্গ গুরুতর, হঠাৎ বা বাড়তে থাকলে এখনই ৯৯৯-এ কল করুন বা নিকটস্থ হাসপাতালের জরুরি বিভাগে যান।"
    : "উপসর্গ গুরুতর, হঠাৎ বা বাড়তে থাকলে ৯৯৯-এ কল করুন বা নিকটস্থ হাসপাতালের জরুরি বিভাগে যান।";
  say("result-alert-message", urgent.message || "", urgent.message ? messageBn : "");
  $("result-alert-call").hidden = level !== "urgent";
  $("result-alert-reasons").replaceChildren(...(level === "urgent" ? urgent.reasons || [] : []).map(reason => say(document.createElement("li"), reason, REASON_BN[reason])));
  const recommended = Array.isArray(data.recommended_specialties) ? data.recommended_specialties : [];
  $("result-guidance").hidden = !recommended.length;
  say("result-guidance-text",
    recommended.length === 2 ? `See ${recommended[0]} or ${recommended[1]}` : recommended.length ? `See ${recommended[0]}` : "",
    recommended.length === 2 ? `${SPECIALTY_BN[recommended[0]] || recommended[0]} বা ${SPECIALTY_BN[recommended[1]] || recommended[1]} দেখান` : recommended.length ? `${SPECIALTY_BN[recommended[0]] || recommended[0]} দেখান` : "");
  if (data.close_call) say("result-guidance-note", "The model scored these two closely, so both are shown. A doctor can confirm which fits.", "দুটির স্কোর কাছাকাছি, তাই দুটোই দেখানো হলো। ডাক্তার নিশ্চিত করবেন কোনটি ঠিক।");
  else if (level === "urgent") say("result-guidance-note", "Suggested from your symptoms after urgent care, not instead of it.", "আগে জরুরি চিকিৎসা নিন, তারপর এই বিশেষজ্ঞ দেখান।");
  else say("result-guidance-note", "Based on the model scores below.", "নিচের মডেল স্কোরের ভিত্তিতে।");
  const why = data.explanation; const words = Array.isArray(why?.words) ? why.words.filter(w => typeof w.word === "string") : [];
  $("result-why").hidden = !words.length;
  if (words.length) {
    const lead = say(document.createElement("span"), `Words that point to ${why.specialty}:`, `${SPECIALTY_BN[why.specialty] || why.specialty} বলার কারণ এই শব্দগুলো:`);
    $("result-why").replaceChildren(lead, ...words.map(w => { const chip = document.createElement("mark"); chip.textContent = w.word; chip.title = tx(`Removing this word lowers the score by ${(w.weight * 100).toFixed(0)} points`, `এই শব্দটি বাদ দিলে স্কোর ${(w.weight * 100).toFixed(0)} পয়েন্ট কমে`); return chip; }));
  }
}
function renderResults(data, scroll = true) {
  if (!Array.isArray(data.predictions) || data.predictions.length !== 3 || data.predictions.some(p => typeof p.specialty !== "string" || !Number.isFinite(p.score) || p.score < 0 || p.score > 1)) {
    showError("The server returned an unexpected result. Please try again.", "সার্ভার থেকে অপ্রত্যাশিত ফলাফল এসেছে। আবার চেষ্টা করুন।"); return;
  }
  state.lastResult = data;
  // Rows that match the advice: recommended specialists first, Emergency Medicine never as a specialist to book.
  const valid = rows => Array.isArray(rows) && rows.length && rows.every(p => typeof p.specialty === "string" && Number.isFinite(p.score) && p.score >= 0 && p.score <= 1);
  const rows = valid(data.display_scores) ? data.display_scores : data.predictions.map((p, i) => ({ ...p, recommended: i === 0, source: "model" }));
  const cards = rows.map(row => {
    const card = document.createElement("article"); card.className = `result-card${row.recommended ? " first recommended" : ""}`;
    const rank = document.createElement("div"); rank.className = "result-rank";
    const label = say(document.createElement("span"), row.recommended ? "SUGGESTED" : "ALSO POSSIBLE", row.recommended ? "পরামর্শ" : "এটাও হতে পারে");
    rank.append(label);
    const title = say(document.createElement("h3"), row.specialty, SPECIALTY_BN[row.specialty]);
    const score = document.createElement("div"); score.className = "result-score";
    const caption = say(document.createElement("span"), "Model score", "মডেল স্কোর");
    const value = document.createElement("strong"); value.textContent = `${(row.score * 100).toFixed(1)}%`; score.append(caption, value);
    card.append(rank, title, score);
    if (row.source === "rule") card.append(say(Object.assign(document.createElement("p"), { className: "result-source" }), "Picked by the urgent-symptom check", "জরুরি লক্ষণ যাচাই থেকে বেছে নেওয়া"));
    return card;
  });
  if (Number.isFinite(data.emergency_signal)) {
    const line = document.createElement("div"); line.className = "emergency-signal";
    const pct = `${(data.emergency_signal * 100).toFixed(1)}%`;
    line.append(say(document.createElement("span"), "Emergency signal · see the warning above", "জরুরি সংকেত · উপরের সতর্কতা দেখুন"), Object.assign(document.createElement("strong"), { textContent: pct }));
    cards.push(line);
  }
  $("result-cards").replaceChildren(...cards);
  $("result-warning").textContent = (data.warnings || []).join(" "); $("result-warning").hidden = !data.warnings?.length;
  renderGuidance(data);
  if (!scroll) return;
  const recommended = Array.isArray(data.recommended_specialties) && data.recommended_specialties.length ? data.recommended_specialties : [data.predictions[0].specialty];
  // One specialist for the whole page (doctor list, hospital finder, booking assistant, care guide),
  // the same one the server explains and marks as suggested first.
  const primary = typeof data.primary_specialty === "string" && data.primary_specialty
    ? data.primary_specialty : (recommended.find(s => s !== "General Medicine") || recommended[0]);
  // A summary the patient may choose to share with a partner hospital when booking (only with consent).
  const heard = !$("readback").hidden && !$("readback-yes").disabled ? $("readback-text").textContent : "";
  const summary = { english: englishText(), bangla: heard, specialty: primary, urgency: data.urgent?.level || "" };
  document.dispatchEvent(new CustomEvent("careroute:prediction", { detail: { specialty: primary, recommended, summary } }));
  loadCareGuide(englishText(), primary, data.urgent?.level || "");
  $("results").hidden = false; $("results").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
}

// ---- Cited care guide (RAG): guidance retrieved from WHO/NHS sources, every sentence cited ----
const el = (tag, cls) => { const node = document.createElement(tag); if (cls) node.className = cls; return node; };
function renderCareGuide() {
  const box = $("care-guide"); const g = state.careGuide;
  if (!g) { box.hidden = true; return; }
  const parts = [say(el("span", "eyebrow"), "Care guide · from trusted sources", "যত্নের নির্দেশিকা · নির্ভরযোগ্য উৎস থেকে")];
  if (g.loading) {
    parts.push(say(el("p", "care-loading"), "Finding guidance from WHO and other trusted sources…", "WHO ও অন্যান্য নির্ভরযোগ্য উৎস থেকে পরামর্শ খুঁজছি…"));
    box.replaceChildren(...parts); box.hidden = false; return;
  }
  if (g.status !== "ok") {
    parts.push(say(el("p", "care-loading"), g.message_en || "No matching guidance found. Please ask your doctor.", g.message_bn));
    box.replaceChildren(...parts); box.hidden = false; return;
  }
  parts.push(say(el("h3"), "What to do next", "এরপর কী করবেন"));
  const words = g.retrieval?.matched_words || [];
  if (words.length) {
    const line = el("p", "care-matched");
    line.append(say(el("span"), "Matched because you mentioned:", "যে কথাগুলোর ভিত্তিতে মেলানো হয়েছে:"), ...words.map(w => Object.assign(el("mark"), { textContent: w })));
    parts.push(line);
  }
  for (const section of g.sections) {
    const block = el("section", `care-section care-${section.key}`);
    const list = el("ul");
    for (const item of section.items) {
      const li = say(el("li"), item.text_en, item.text_bn);
      for (const n of item.citations) {
        const cite = Object.assign(el("a", "care-cite"), { href: `#care-src-${n}`, textContent: `[${n}]` });
        cite.setAttribute("aria-label", tx(`Source ${n}`, `উৎস ${n}`)); li.append(cite);
      }
      list.append(li);
    }
    block.append(say(el("h4"), section.title_en, section.title_bn), list); parts.push(block);
  }
  const sources = el("ol", "care-sources");
  for (const src of g.sources) {
    const li = el("li"); li.id = `care-src-${src.n}`;
    // Publisher and a neutral label only: source titles often name a condition, and ShebaRoute doesn't diagnose.
    const link = say(Object.assign(el("a"), { href: src.url, target: "_blank", rel: "noopener noreferrer" }), src.label_en, src.label_bn);
    li.append(link, document.createTextNode(` · ${src.publisher} · ${src.date}`)); sources.append(li);
  }
  parts.push(say(el("strong"), "Sources", "উৎস"), sources);
  parts.push(say(el("small"), "Written for you by AI from the sources above. Every sentence was checked against its source; anything unsupported was removed.",
    "উপরের উৎস থেকে AI আপনার জন্য লিখেছে। প্রতিটি বাক্য উৎসের সাথে মিলিয়ে দেখা হয়েছে; যা মেলেনি তা বাদ দেওয়া হয়েছে।"));
  parts.push(say(el("small"), g.notice_en, g.notice_bn));
  box.replaceChildren(...parts); box.hidden = false;
}
async function loadCareGuide(text, specialty, urgency) {
  const generation = state.careGeneration = (state.careGeneration || 0) + 1;
  state.careGuide = { loading: true }; renderCareGuide();
  try {
    const response = await fetch("/api/care-guide", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ english_symptoms: text, specialty, urgency: urgency || "" }), signal: AbortSignal.timeout(30000) });
    const data = await response.json();
    if (generation !== state.careGeneration) return;
    if (!response.ok || !Array.isArray(data.sections)) throw new Error("care guide unavailable");
    state.careGuide = data;
  } catch {
    if (generation !== state.careGeneration) return;
    state.careGuide = null;
  }
  renderCareGuide();
}
$("predict-button").addEventListener("click", async () => {
  if (state.mode !== "english" && !$("translation-confirmed").checked) { showError("Confirm what we understood first.", "আগে নিশ্চিত করুন: হ্যাঁ, ঠিক আছে।"); return; }
  clearResults(); const data = await api("/api/predict", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ english_symptoms: englishText() }) }, "Finding who you should see…", "কোন ডাক্তার দেখাবেন খুঁজছি…");
  if (data) renderResults(data);
});

async function checkHealth() {
  try {
    const response = await fetch("/api/health", { cache: "no-store", signal: AbortSignal.timeout(5000) });
    if (!response.ok) throw new Error("unavailable"); state.health = await response.json();
    if (state.health.ready) say("health-text", "Ready when you are.", "আপনি প্রস্তুত হলেই শুরু করুন।");
    else if (state.health.status === "loading") say("health-text", "Preparing services. First start can take a few minutes.", "সেবা চালু হচ্ছে। প্রথমবার কয়েক মিনিট লাগতে পারে।");
    else say("health-text", "Some services need attention. See details.", "কিছু সেবা এখন চালু নেই। বিস্তারিত দেখুন।");
    $("health-indicator").classList.toggle("ready", state.health.ready);
    const names = { classifier: tx("Specialty suggestions", "বিশেষজ্ঞ পরামর্শ"), speech: tx("Bangla voice", "বাংলা ভয়েস"), text_translation: tx("Bangla text", "বাংলা লেখা") };
    $("health-details").replaceChildren(...Object.entries(state.health.models).map(([name, model]) => {
      const p = document.createElement("p"); const strong = document.createElement("strong"); strong.textContent = `${names[name]}: ${model.status}`;
      const small = document.createElement("small"); small.textContent = model.message; p.append(strong, small); return p;
    }));
  } catch {
    state.health = null; say("health-text", "Server unavailable. Check your connection.", "সার্ভার পাওয়া যাচ্ছে না। সংযোগ দেখুন।");
    $("health-indicator").classList.remove("ready"); say("health-details", "The server could not be reached.", "সার্ভারে পৌঁছানো যায়নি।");
  } finally { syncControls(); }
}
$("health-details-toggle").addEventListener("click", () => { const open = $("health-details").hidden; $("health-details").hidden = !open; $("health-details-toggle").setAttribute("aria-expanded", String(open)); });
document.addEventListener("visibilitychange", () => { if (document.hidden && recording()) stopRecording(); if (!document.hidden) checkHealth(); });
window.addEventListener("pagehide", () => { stopRecording(true); state.request?.abort(); state.audio = null; });
syncControls(); checkHealth(); setInterval(() => { if (!document.hidden) checkHealth(); }, 8000);
// Language toggle: redraw the parts built from data (results, service details).
document.addEventListener("shebaroute:lang", () => {
  if (state.lastResult && !$("results").hidden) renderResults(state.lastResult, false);
  if (state.careGuide && !$("results").hidden) renderCareGuide();
  if (!recording()) $("record-button").setAttribute("aria-label", tx("Start recording Bangla symptoms", "বাংলায় সমস্যার কথা রেকর্ড করুন"));
  checkHealth();
});
