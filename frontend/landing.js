"use strict";
// Landing page: the "14 specialties" tile cycles through patient-friendly specialty names.
(() => {
  const ticker = document.querySelector(".bn-ticker span");
  if (!ticker) return;
  const NAMES = ["Cardiology", "Neurology", "ENT", "Dermatology", "Pulmonology", "Orthopedics", "Endocrinology", "Ophthalmology"];
  const bn = name => (window.ShebaRoute && window.ShebaRoute.specialtyBn && window.ShebaRoute.specialtyBn[name]) || name;
  const tx = (en, b) => (window.ShebaRoute ? window.ShebaRoute.tx(en, b) : en);
  let i = 0, timer = null;
  function show() {
    const name = NAMES[i++ % NAMES.length];
    ticker.classList.remove("in"); void ticker.offsetWidth;
    ticker.textContent = tx(name, bn(name)); ticker.classList.add("in");
  }
  function start() { if (!timer) timer = setInterval(show, 1800); }
  function stop() { clearInterval(timer); timer = null; }
  show();
  if (!matchMedia("(prefers-reduced-motion: reduce)").matches) start();
  document.addEventListener("shebaroute:lang", () => { i = Math.max(0, i - 1); show(); });
  // No hidden work: pause while the tab is in the background.
  document.addEventListener("visibilitychange", () => (document.hidden ? stop() : !matchMedia("(prefers-reduced-motion: reduce)").matches && start()));
})();

// "What you get" tile: a symptom is typed, then the suggested specialist appears. Loops through examples.
(() => {
  const tile = document.querySelector(".bn-result");
  if (!tile) return;
  const typed = tile.querySelector(".bn-typed"), caret = tile.querySelector(".bn-caret");
  const see = tile.querySelector(".bn-see"), answer = tile.querySelector(".bn-answer"), chips = tile.querySelector(".bn-chips");
  const EXAMPLES = [
    { en: "chest pain for two days", bn: "দুই দিন ধরে বুকে ব্যথা", sp: "Cardiology", words: ["chest", "pain"] },
    { en: "itchy red rash on my arms", bn: "হাতে লাল লাল চুলকানি", sp: "Dermatology", words: ["itchy", "rash"] },
    { en: "my vision has gone blurry", bn: "চোখে ঝাপসা দেখছি", sp: "Ophthalmology", words: ["vision", "blurry"] },
  ];
  const isBn = () => document.documentElement.lang === "bn";
  const spBn = name => (window.ShebaRoute && window.ShebaRoute.specialtyBn && window.ShebaRoute.specialtyBn[name]) || name;
  // Split by user-perceived characters so Bangla conjuncts never appear half-typed.
  const graphemes = text => (window.Intl && Intl.Segmenter) ? [...new Intl.Segmenter(isBn() ? "bn" : "en", { granularity: "grapheme" }).segment(text)].map(s => s.segment) : [...text];
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let index = 0, run = 0, visible = true;
  const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

  function paintAnswer(ex) {
    answer.textContent = isBn() ? `${spBn(ex.sp)} দেখান` : `See ${ex.sp}`;
    answer.dataset.en = `See ${ex.sp}`; answer.dataset.bn = `${spBn(ex.sp)} দেখান`;
    chips.replaceChildren(...ex.words.map(w => { const m = document.createElement("mark"); m.textContent = w; return m; }));
  }
  function showStatic() {
    const ex = EXAMPLES[0]; typed.textContent = isBn() ? ex.bn : ex.en; paintAnswer(ex);
    tile.classList.add("is-answered"); caret.hidden = true;
  }
  async function loop() {
    const id = ++run;
    while (id === run) {
      if (!visible || document.hidden) { await wait(400); continue; }
      const ex = EXAMPLES[index++ % EXAMPLES.length];
      tile.classList.remove("is-answered", "is-leaving"); caret.hidden = false; typed.textContent = ""; paintAnswer(ex);
      for (const g of graphemes(isBn() ? ex.bn : ex.en)) {
        if (id !== run) return;
        typed.textContent += g; await wait(52 + Math.random() * 40);
      }
      await wait(380); if (id !== run) return;
      caret.hidden = true; tile.classList.add("is-answered");
      await wait(2800); if (id !== run) return;
      tile.classList.add("is-leaving");
      await wait(260);
    }
  }
  if (reduced) { showStatic(); document.addEventListener("shebaroute:lang", showStatic); return; }
  if ("IntersectionObserver" in window) new IntersectionObserver(([e]) => { visible = e.isIntersecting; }).observe(tile);
  document.addEventListener("shebaroute:lang", () => { index = Math.max(0, index - 1); loop(); });
  loop();
})();
