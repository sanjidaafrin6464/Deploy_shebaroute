/* ShebaRoute preferences: language (Bangla / English) and theme (light / dark).
   Loaded in <head> without defer so the saved choice applies before the first paint.
   Page text is written in English in the HTML; elements carry their Bangla in data attributes:
     data-bn="…"            text content
     data-bn-html="…"       static markup (our own strings only, never user input)
     data-bn-placeholder / data-bn-aria-label / data-bn-title / data-bn-alt   attributes
   Other scripts read the language from <html lang> and listen for "shebaroute:lang". */
(() => {
  "use strict";
  const root = document.documentElement;
  const read = key => { try { return localStorage.getItem(key); } catch { return null; } };
  const write = (key, value) => { try { localStorage.setItem(key, value); } catch { /* private mode: still works for this visit */ } };

  // Bangla first: this is built for people who are most comfortable in Bangla.
  const savedLang = read("shebaroute-lang");
  const lang = savedLang === "en" || savedLang === "bn" ? savedLang : "bn";
  const savedTheme = read("shebaroute-theme");
  const theme = savedTheme === "dark" || savedTheme === "light" ? savedTheme
    : (window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  root.lang = lang;
  root.dataset.theme = theme;

  const ATTRS = ["placeholder", "aria-label", "title", "alt"];

  function translate(scope = document) {
    const bn = root.lang === "bn";
    scope.querySelectorAll("[data-bn], [data-bn-html]").forEach(el => {
      if (el.dataset.bnHtml !== undefined) {
        if (el.dataset.enHtml === undefined) el.dataset.enHtml = el.innerHTML;
        el.innerHTML = bn ? el.dataset.bnHtml : el.dataset.enHtml;
      } else {
        if (el.dataset.en === undefined) el.dataset.en = el.textContent;
        el.textContent = bn ? el.dataset.bn : el.dataset.en;
      }
    });
    for (const attr of ATTRS) {
      const key = "bn" + attr.replace(/(^|-)(\w)/g, (_, __, c) => c.toUpperCase());
      const enKey = "en" + key.slice(2);
      scope.querySelectorAll(`[data-bn-${attr}]`).forEach(el => {
        if (el.dataset[enKey] === undefined) el.dataset[enKey] = el.getAttribute(attr) || "";
        el.setAttribute(attr, bn ? el.dataset[key] : el.dataset[enKey]);
      });
    }
  }

  function syncToggles() {
    document.querySelectorAll("[data-lang-toggle]").forEach(button => {
      const bn = root.lang === "bn";
      button.setAttribute("aria-pressed", String(!bn));
      button.setAttribute("aria-label", bn ? "Switch to English" : "বাংলায় দেখুন");
      button.querySelector("[data-lang-current]")?.replaceChildren(bn ? "বাং" : "EN");
      button.querySelector("[data-lang-next]")?.replaceChildren(bn ? "EN" : "বাং");
    });
    document.querySelectorAll("[data-theme-toggle]").forEach(button => {
      const dark = root.dataset.theme === "dark";
      button.setAttribute("aria-pressed", String(dark));
      button.setAttribute("aria-label", root.lang === "bn" ? (dark ? "লাইট মোড" : "ডার্ক মোড") : (dark ? "Switch to light mode" : "Switch to dark mode"));
    });
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = root.dataset.theme === "dark" ? "#041D23" : "#0B3F4B";
  }

  function setLang(next) {
    root.lang = next; write("shebaroute-lang", next);
    translate(); syncToggles();
    document.dispatchEvent(new CustomEvent("shebaroute:lang", { detail: { lang: next } }));
  }
  function setTheme(next) {
    root.dataset.theme = next; write("shebaroute-theme", next); syncToggles();
  }

  // Patient-friendly Bangla names for the model's 14 specialties.
  const specialtyBn = {
  "Cardiology": "হৃদরোগ বিশেষজ্ঞ", "Dermatology": "চর্মরোগ বিশেষজ্ঞ", "ENT": "নাক-কান-গলা বিশেষজ্ঞ",
  "General Medicine": "মেডিসিন বিশেষজ্ঞ", "Emergency Medicine": "মেডিসিন বিশেষজ্ঞ", "Endocrinology": "হরমোন ও ডায়াবেটিস বিশেষজ্ঞ", "Gastroenterology": "পেট ও লিভার বিশেষজ্ঞ",
  "Mental Health": "মানসিক স্বাস্থ্য বিশেষজ্ঞ", "Neurology": "স্নায়ুরোগ বিশেষজ্ঞ", "Oncology": "ক্যান্সার বিশেষজ্ঞ",
  "Ophthalmology": "চক্ষু বিশেষজ্ঞ", "Orthopedics": "হাড় ও জোড়া বিশেষজ্ঞ", "Pulmonology": "বক্ষব্যাধি বিশেষজ্ঞ",
  "Rheumatology": "বাতরোগ বিশেষজ্ঞ", "Urology": "কিডনি ও মূত্রনালি বিশেষজ্ঞ",
};

  // Asked once per browser before the first recording: the voice may leave this app (Groq).
  function voiceConsent() {
    if (read("shebaroute-voice-consent") === "yes") return Promise.resolve(true);
    return new Promise(done => {
      const box = document.createElement("dialog");
      box.className = "voice-consent"; box.setAttribute("aria-labelledby", "voice-consent-title");
      const add = (parent, tag, en, bn) => { const node = document.createElement(tag); node.dataset.bn = bn; node.textContent = en; parent.append(node); return node; };
      add(box, "h2", "Before you record", "রেকর্ড করার আগে").id = "voice-consent-title";
      add(box, "p", "To turn your voice into text, the recording may be sent to Groq, an outside AI company. ShebaRoute deletes its own copy right after. Don't say your name or number.",
        "আপনার কথা লেখায় রূপান্তর করতে রেকর্ডিংটি Groq নামের বাইরের একটি এআই কোম্পানির কাছে যেতে পারে। শেবারুট নিজের কপি সঙ্গে সঙ্গে মুছে ফেলে। নাম বা নম্বর বলবেন না।");
      const link = add(box, "a", "Read the privacy page", "গোপনীয়তার পাতা পড়ুন"); link.href = "/privacy"; link.target = "_blank"; link.rel = "noopener";
      const row = document.createElement("div"); row.className = "voice-consent-actions"; box.append(row);
      const no = add(row, "button", "No, I'll type", "না, লিখে জানাব"), yes = add(row, "button", "I agree", "আমি রাজি");
      no.type = yes.type = "button"; no.className = "secondary-action"; yes.className = "primary-action";
      const close = agreed => { if (agreed) write("shebaroute-voice-consent", "yes"); box.remove(); done(agreed); };
      yes.addEventListener("click", () => close(true)); no.addEventListener("click", () => close(false));
      box.addEventListener("cancel", event => { event.preventDefault(); close(false); });
      document.body.append(box); translate(box); box.showModal();
    });
  }

  window.ShebaRoute = Object.assign(window.ShebaRoute || {}, {
    specialtyBn,
    get lang() { return root.lang === "bn" ? "bn" : "en"; },
    tx: (en, bn) => (root.lang === "bn" && bn ? bn : en),
    translate, setLang, setTheme, voiceConsent,
  });

  document.addEventListener("DOMContentLoaded", () => {
    translate(); syncToggles();
    document.querySelectorAll("[data-lang-toggle]").forEach(b => b.addEventListener("click", () => setLang(root.lang === "bn" ? "en" : "bn")));
    document.querySelectorAll("[data-theme-toggle]").forEach(b => b.addEventListener("click", () => setTheme(root.dataset.theme === "dark" ? "light" : "dark")));
  });
})();
