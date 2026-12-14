"use strict";
(() => {
  const el = id => document.getElementById(id);
  const state = { origin: null, originLabel: "", specialty: null, catalogue: null, doctors: [], selected: null,
    slots: [], appointmentMode: "demo", hospitalEpoch: 0, doctorEpoch: 0, bookingEpoch: 0, bookingBusy: false, maps: {}, markers: {} };
  const notice = "DEMO APPOINTMENT ONLY. This request is not sent to a real doctor or hospital.";
  const money = value => `৳${Number(value).toLocaleString("en-BD")}`;
  const dates = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Dhaka", weekday: "short", day: "numeric", month: "short", year: "numeric" });
  const times = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Dhaka", hour: "numeric", minute: "2-digit", hour12: true });
  const tx = (en, bn) => (window.ShebaRoute ? window.ShebaRoute.tx(en, bn) : en);
  const spBn = name => (window.ShebaRoute && window.ShebaRoute.specialtyBn && window.ShebaRoute.specialtyBn[name]) || name;
  // Text in both languages; prefs.js swaps it when the language toggle is used.
  function bi(tag, en, bn, className) { const n = node(tag, null, className); n.dataset.en = en; n.dataset.bn = bn || en; n.textContent = tx(en, bn); return n; }
  function sayIn(id, en, bn) { const n = el(id); n.dataset.en = en; n.dataset.bn = bn || en; n.textContent = tx(en, bn); }
  function node(tag, text, className) { const n = document.createElement(tag); if (text != null) n.textContent = text; if (className) n.className = className; return n; }
  function message(id, text) { el(id).textContent = text || ""; el(id).hidden = !text; }
  function link(text, href) {
    const a = node("a", text); try { const u = new URL(href); if (!["https:", "http:"].includes(u.protocol)) throw Error(); a.href = u.href; a.target = "_blank"; a.rel = "noopener noreferrer"; } catch { a.removeAttribute("href"); } return a;
  }
  function button(text, handler, className = "secondary-action") { const b = node("button", text, className); b.type = "button"; b.addEventListener("click", handler); return b; }
  async function json(path, options = {}) {
    const response = await fetch(path, { credentials: "same-origin", signal: AbortSignal.timeout(30000), ...options });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error?.message || "The request could not be completed. Please try again.");
    return data;
  }
  const configPromise = json("/api/public-config").catch(() => null);
  configPromise.then(config => {
    state.appointmentMode = config?.appointment_mode || "demo";
    const saved = state.appointmentMode !== "demo";
    el("show-my-appointments").hidden = !saved;
    if (saved) sayIn("booking-retention-note", "This optional mode saves a fictional demo request. No real doctor is contacted.", "এই ঐচ্ছিক মোডে কাল্পনিক ডেমো অনুরোধ সংরক্ষণ করা হয়। কোনো আসল ডাক্তারকে পাঠানো হয় না।");
  });
  // In demo mode, say plainly that the hospitals are fictional and the map is OpenStreetMap.
  configPromise.then(config => {
    if (config?.places_mode !== "demo") return;
    const tag = document.querySelector("#hospital-panel .eyebrow");
    if (tag) { tag.dataset.en = "Demo hospitals · OpenStreetMap"; tag.dataset.bn = "ডেমো হাসপাতাল · OpenStreetMap"; tag.textContent = tx(tag.dataset.en, tag.dataset.bn); }
    const sub = document.querySelector("#open-hospitals > span:last-child");
    if (sub) { sub.dataset.en = "Fictional Dhaka hospitals for the demo. Real ones with Google Maps."; sub.dataset.bn = "ডেমোর জন্য ঢাকার কাল্পনিক হাসপাতাল। আসলগুলো Google Maps দিয়ে।"; sub.textContent = tx(sub.dataset.en, sub.dataset.bn); }
  });
  let mapsPromise;
  async function mapsAPI() {
    const config = await configPromise;
    if (!config?.google_maps_browser_key) throw new Error("Map unavailable: set the restricted GOOGLE_MAPS_BROWSER_KEY in .env and restart. Lists and demo requests can still be used.");
    if (!mapsPromise) {
      mapsPromise = new Promise((resolve, reject) => {
        const timeout = setTimeout(() => reject(new Error("Google Maps took too long to load. Check your internet connection and key restrictions.")), 20000);
        window.initCareRouteMaps = () => { clearTimeout(timeout); resolve(window.google.maps); };
        window.gm_authFailure = () => { clearTimeout(timeout); reject(new Error("Google Maps rejected the browser key. Check billing, Maps JavaScript API and referrer restrictions.")); };
        const script = document.createElement("script");
        script.async = true;
        script.src = "https://maps.googleapis.com/maps/api/js?" + new URLSearchParams({ key: config.google_maps_browser_key, loading: "async", callback: "initCareRouteMaps", v: "weekly", libraries: "marker" });
        script.onerror = () => { clearTimeout(timeout); reject(new Error("Google Maps could not load. Check your connection.")); };
        document.head.append(script);
      });
    }
    return mapsPromise;
  }
  // Demo mode: a free OpenStreetMap via Leaflet 1.9.4 (pinned, integrity-checked, loaded only when needed).
  let leafletPromise;
  function leafletAPI() {
    if (!leafletPromise) leafletPromise = new Promise((resolve, reject) => {
      const css = document.createElement("link");
      Object.assign(css, { rel: "stylesheet", href: "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css", integrity: "sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=", crossOrigin: "" });
      const js = document.createElement("script");
      Object.assign(js, { src: "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js", integrity: "sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=", crossOrigin: "", async: true });
      js.onload = () => resolve(window.L);
      js.onerror = () => { leafletPromise = null; reject(new Error(tx("The map could not load. Check your internet connection.", "ম্যাপ লোড হয়নি। ইন্টারনেট সংযোগ দেখুন।"))); };
      document.head.append(css, js);
    });
    return leafletPromise;
  }
  async function drawDemoMap(points, origin, current) {
    const container = el("hospital-map");
    const L = await leafletAPI();
    if (!current()) return;
    if (state.leaflet) { state.leaflet.remove(); state.leaflet = null; }
    container.replaceChildren();
    const map = L.map(container, { zoomControl: true, attributionControl: true, scrollWheelZoom: false });
    state.leaflet = map;
    // OSM's tile policy requires a Referer; send only our origin (the page keeps no-referrer for everything else).
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap contributors", referrerPolicy: "strict-origin-when-cross-origin" }).addTo(map);
    const bounds = [];
    if (origin) { L.marker([origin.lat, origin.lng], { icon: L.divIcon({ className: "", html: '<div class="map-you"></div>', iconSize: [18, 18] }), title: tx("You", "আপনি") }).addTo(map); bounds.push([origin.lat, origin.lng]); }
    points.forEach((p, i) => {
      const icon = L.divIcon({ className: "", html: `<div class="map-pin">${i + 1}</div>`, iconSize: [32, 32], iconAnchor: [16, 16] });
      const box = node("div", null, "map-info");
      box.append(node("strong", tx(p.name, p.name_bn)), node("p", p.distance_km == null ? "" : tx(`${p.distance_km.toFixed(1)} km away`, `${p.distance_km.toFixed(1)} কিমি দূরে`)), link(tx("Directions ↗", "পথ দেখুন ↗"), p.directions_url));
      L.marker([p.latitude, p.longitude], { icon, title: p.name }).addTo(map).bindPopup(box);
      bounds.push([p.latitude, p.longitude]);
    });
    if (bounds.length > 1) map.fitBounds(bounds, { padding: [30, 30], maxZoom: 15 });
    else if (bounds.length) map.setView(bounds[0], 14);
    else map.setView([23.7806, 90.4], 12);
    setTimeout(() => map.invalidateSize(), 50);
  }
  async function drawMap(kind, points, origin = null, current = () => true) {
    const container = el("hospital-map");
    const mode = (await configPromise)?.places_mode;
    if (mode === "demo") {
      try { await drawDemoMap(points.filter(p => Number.isFinite(p.latitude) && Number.isFinite(p.longitude)), origin, current); }
      catch (error) { if (current()) container.replaceChildren(node("span", error.message, "map-error")); }
      return;
    }
    try {
      const g = await mapsAPI(); const config = await configPromise;
      if (!current()) return;
      const { AdvancedMarkerElement } = await g.importLibrary("marker");
      if (!current()) return;
      const valid = points.filter(p => Number.isFinite(p.latitude) && Number.isFinite(p.longitude));
      if (!valid.length && !origin) { container.replaceChildren(node("span", "No locations to display.")); return; }
      const center = origin || { lat: valid[0].latitude, lng: valid[0].longitude };
      if (!state.maps[kind]) {
        container.replaceChildren();
        state.maps[kind] = new g.Map(container, { center, zoom: 13, mapId: config.google_maps_map_id, streetViewControl: false, mapTypeControl: false });
      }
      const map = state.maps[kind];
      (state.markers[kind] || []).forEach(m => { m.map = null; }); state.markers[kind] = [];
      const bounds = new g.LatLngBounds(); const info = new g.InfoWindow();
      const add = (position, label, title, onClick) => {
        const content = node("div", label, "map-pin");
        const marker = new AdvancedMarkerElement({ map, position, title, content });
        if (onClick) marker.addListener("click", () => onClick(marker));
        state.markers[kind].push(marker); bounds.extend(position);
      };
      if (origin) add(origin, "●", "Your selected search location");
      valid.forEach((p, index) => {
        const name = p.name;
        add({ lat: p.latitude, lng: p.longitude }, String(index + 1), name, marker => {
          const content = node("div", null, "map-info"); content.append(node("strong", name));
          content.append(node("p", p.address));
          content.append(link("Directions on Google Maps ↗", p.directions_url));
          info.setContent(content); info.open({ map, anchor: marker });
        });
      });
      map.fitBounds(bounds, 40);
      g.event.addListenerOnce(map, "idle", () => { if (map.getZoom() > 15) map.setZoom(15); });
    } catch (error) { if (current()) container.replaceChildren(node("span", error.message, "map-error")); }
  }
  function toggle(id, control) { const open = el(id).hidden; el(id).hidden = !open; el(control).setAttribute("aria-expanded", String(open)); return open; }
  function resetMap(kind, text) {
    if (state.leaflet) { state.leaflet.remove(); state.leaflet = null; }
    (state.markers[kind] || []).forEach(marker => { marker.map = null; });
    state.markers[kind] = []; delete state.maps[kind];
    el("hospital-map").replaceChildren(node("span", text));
  }
  el("open-hospitals").addEventListener("click", () => toggle("hospital-panel", "open-hospitals"));
  el("open-doctors").addEventListener("click", async () => {
    if (toggle("doctor-panel", "open-doctors")) await initCatalogue();
  });
  function hospitalBusy(busy) { el("locate-me").disabled = busy; el("search-location").disabled = busy; el("radius").disabled = busy; }
  function attributions(parent, values) {
    for (const item of values || []) if (item.provider) parent.append(link(`Source: ${item.provider}`, item.providerUri));
  }
  function facilityCard(place, index, details = false) {
    const card = node("article", null, "facility-card");
    if (!place.is_demo) { const source = node("span", "Google Maps", "google-attribution"); source.setAttribute("translate", "no"); card.append(source); }
    const n2 = String(index + 1).padStart(2, "0");
    if (place.is_demo) card.append(bi("span", "Demo data", "ডেমো ডেটা", "demo-badge"));
    card.append(bi("span", details ? "HOSPITAL DETAILS" : `NEARBY · ${n2}`, details ? "হাসপাতালের বিস্তারিত" : `কাছাকাছি · ${n2}`, "choice-index"), bi("h4", place.name, place.name_bn || place.name), place.address ? bi("p", place.address, place.address_bn || place.address) : bi("p", "Address unavailable", "ঠিকানা পাওয়া যায়নি"));
    if (place.departments?.length) card.append(bi("p", place.departments.join(" · "), place.departments.map(spBn).join(" · "), "facility-depts"));
    const km = place.distance_km == null ? null : place.distance_km.toFixed(1);
    const ratingEn = place.rating == null ? "No rating" : `${place.rating} / 5 · ${place.rating_count || 0} ratings`;
    const ratingBn = place.rating == null ? "রেটিং নেই" : `${place.rating} / ৫ · ${place.rating_count || 0}টি রেটিং`;
    card.append(bi("p", ratingEn + (km ? ` · ${km} km away` : ""), ratingBn + (km ? ` · ${km} কিমি দূরে` : ""), "facility-meta"));
    if (!place.demo_call) card.append(place.phone ? bi("p", `Phone: ${place.phone}`, `ফোন: ${place.phone}`, "facility-meta") : bi("p", "Phone unavailable", "ফোন নম্বর নেই", "facility-meta"));
    if (place.open_now != null) card.append(place.open_now ? bi("p", "Open now", "এখন খোলা", "facility-open") : bi("p", "Closed now", "এখন বন্ধ", "facility-closed"));
    if (place.business_status && place.business_status !== "OPERATIONAL") card.append(node("p", place.business_status.replaceAll("_", " "), "status-message"));
    const actions = node("div", null, "facility-actions");
    if (!details) actions.append(button("View details", async () => {
      try { const value = await json("/api/places/" + encodeURIComponent(place.place_id)); el("hospital-details").replaceChildren(facilityCard(value, 0, true)); el("hospital-details").hidden = false; el("hospital-details").scrollIntoView({ block: "nearest", behavior: "smooth" }); }
      catch (error) { message("hospital-error", error.message); }
    }));
    if (!details) { const more = actions.lastChild; more.dataset.en = "View details"; more.dataset.bn = "বিস্তারিত"; more.textContent = tx("View details", "বিস্তারিত"); }
    if (place.phone) { const call = bi("a", `Call ${place.phone}`, `কল করুন ${place.phone}`, "call-action"); call.href = "tel:" + place.phone.replace(/[^+\d]/g, ""); actions.append(call); }
    else if (place.demo_call) {
      // Demo hospitals have no phone numbers, so a demo can never dial a real person.
      const call = bi("button", "Call", "কল করুন", "call-action"); call.type = "button";
      const note = bi("p", "Demo: in the real app this calls the hospital.", "ডেমো: আসল অ্যাপে এটি হাসপাতালে কল করবে।", "demo-call-note"); note.hidden = true;
      call.addEventListener("click", () => { note.hidden = false; });
      actions.append(call); card.append(note);
    }
    const twoLang = (a, en, bn) => { a.dataset.en = en; a.dataset.bn = bn; a.textContent = tx(en, bn); return a; };
    actions.append(twoLang(link("Directions ↗", place.directions_url), "Directions ↗", "পথ দেখুন ↗"));
    if (place.google_maps_url) actions.append(link("Google Maps ↗", place.google_maps_url));
    if (place.website) actions.append(twoLang(link("Website ↗", place.website), "Website ↗", "ওয়েবসাইট ↗"));
    card.append(actions); attributions(card, place.attributions); return card;
  }
  const bnNum = v => String(v).replace(/[0-9]/g, d => "০১২৩৪৫৬৭৮৯"[d]);
  async function searchHospitals(origin, label, labelBn = label) {
    const epoch = ++state.hospitalEpoch; state.origin = origin; state.originLabel = label; state.originLabelBn = labelBn;
    hospitalBusy(true); message("hospital-error", ""); el("hospital-details").hidden = true;
    resetMap("hospital", tx("Loading the map…", "ম্যাপ লোড হচ্ছে…"));
    sayIn("location-status", `Searching near ${label}…`, `${labelBn}-এর কাছে খোঁজা হচ্ছে…`);
    el("hospital-list").replaceChildren(bi("p", "Finding hospitals…", "হাসপাতাল খোঁজা হচ্ছে…", "empty-note"));
    try {
      const query = new URLSearchParams({ latitude: origin.lat, longitude: origin.lng, radius_km: el("radius").value });
      if (state.specialty) query.set("specialty", state.specialty);
      const data = await json("/api/places/nearby?" + query);
      if (epoch !== state.hospitalEpoch) return;
      const kindEn = data.specialty ? `${data.specialty} places` : "hospitals and clinics";
      const kindBn = data.specialty ? `${spBn(data.specialty)}-এর জন্য ${bnNum(data.places.length)}টি জায়গা` : `${bnNum(data.places.length)}টি হাসপাতাল ও ক্লিনিক`;
      if (data.is_demo) sayIn("location-status", `${data.places.length} ${kindEn} within ${data.radius_km} km of ${label}. Demo data: fictional hospitals.`, `${labelBn}-এর ${bnNum(data.radius_km)} কিমির মধ্যে ${kindBn}। ডেমো ডেটা: কাল্পনিক হাসপাতাল।`);
      else sayIn("location-status", `${data.places.length} ${kindEn} within ${data.radius_km} km of ${label}. From Google Maps.`, `${labelBn}-এর ${bnNum(data.radius_km)} কিমির মধ্যে ${kindBn}। Google Maps থেকে।`);
      if (data.outside_coverage) message("hospital-error", tx("Demo hospitals only cover Dhaka. Type an area like Dhanmondi or Mirpur.", "ডেমো হাসপাতাল শুধু ঢাকায়। ধানমন্ডি বা মিরপুরের মতো এলাকার নাম লিখুন।"));
      el("hospital-list").replaceChildren(...(data.places.length ? data.places.map((p, i) => facilityCard(p, i)) : [bi("p", "Nothing found in this area. Try a wider radius or another place.", "এই এলাকায় কিছু পাওয়া যায়নি। দূরত্ব বাড়িয়ে বা অন্য জায়গায় খুঁজুন।", "empty-note")]));
      drawMap("hospital", data.places, origin, () => epoch === state.hospitalEpoch);
    } catch (error) {
      if (epoch === state.hospitalEpoch) { message("hospital-error", error.message); resetMap("hospital", tx("The map isn't available right now.", "এখন ম্যাপ দেখানো যাচ্ছে না।")); el("hospital-list").replaceChildren(bi("p", "No hospitals loaded.", "কোনো হাসপাতাল লোড হয়নি।", "empty-note")); sayIn("location-status", "Search unavailable.", "এখন খোঁজা যাচ্ছে না।"); }
    } finally { if (epoch === state.hospitalEpoch) hospitalBusy(false); }
  }
  el("locate-me").addEventListener("click", () => {
    if (!navigator.geolocation) return message("hospital-error", tx("Your browser can't share location. Search an address instead.", "আপনার ব্রাউজার লোকেশন দিতে পারে না। ঠিকানা লিখে খুঁজুন।"));
    message("hospital-error", ""); hospitalBusy(true); const epoch = ++state.hospitalEpoch;
    sayIn("location-status", "Waiting for your location permission…", "লোকেশনের অনুমতির অপেক্ষায়…");
    navigator.geolocation.getCurrentPosition(position => {
      if (epoch !== state.hospitalEpoch) return;
      el("location-matches").replaceChildren();
      searchHospitals({ lat: position.coords.latitude, lng: position.coords.longitude }, "you", "আপনার");
    }, error => { if (epoch === state.hospitalEpoch) { hospitalBusy(false); sayIn("location-status", "Search an address to continue.", "ঠিকানা লিখে খুঁজুন।"); message("hospital-error", error.code === 1 ? tx("Location permission was denied. Type an area instead.", "লোকেশনের অনুমতি দেওয়া হয়নি। এলাকার নাম লিখে খুঁজুন।") : tx("Your location could not be found. Type an area instead.", "আপনার লোকেশন পাওয়া যায়নি। এলাকার নাম লিখে খুঁজুন।")); } }, { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 });
  });
  el("location-form").addEventListener("submit", async event => {
    event.preventDefault(); const epoch = ++state.hospitalEpoch; hospitalBusy(true); message("hospital-error", "");
    el("location-matches").replaceChildren(); sayIn("location-status", "Searching places…", "জায়গা খোঁজা হচ্ছে…");
    try {
      const data = await json("/api/places/locations?q=" + encodeURIComponent(el("location-query").value.trim()));
      if (epoch !== state.hospitalEpoch) return;
      if (data.locations.length) sayIn("location-status", "Pick a place below to find hospitals near it.", "নিচ থেকে একটি জায়গা বেছে নিন।");
      else sayIn("location-status", "No matching places. Try a more specific area.", "মিলছে না। আরও নির্দিষ্ট এলাকার নাম লিখুন।");
      if (data.locations.length && !data.is_demo) { const attribution = node("span", "Google Maps", "google-attribution"); attribution.setAttribute("translate", "no"); el("location-matches").append(attribution); }
      for (const p of data.locations) {
        if (!Number.isFinite(p.latitude) || !Number.isFinite(p.longitude)) continue;
        const label = tx(p.name, p.name_bn || p.name);
        const item = button(p.is_demo ? label : `${p.name} · ${p.address || ""}`, () => { el("location-matches").replaceChildren(); searchHospitals({ lat: p.latitude, lng: p.longitude }, p.name, p.name_bn || p.name); }, "location-match");
        el("location-matches").append(item); attributions(el("location-matches"), p.attributions);
      }
    } catch (error) { if (epoch === state.hospitalEpoch) message("hospital-error", error.message); }
    finally { if (epoch === state.hospitalEpoch) hospitalBusy(false); }
  });
  el("radius").addEventListener("change", () => { if (state.origin) searchHospitals(state.origin, state.originLabel, state.originLabelBn); });

  async function initCatalogue() {
    if (state.catalogue) return;
    try {
      const data = await json("/api/demo/doctors"); state.catalogue = data;
      el("doctor-specialty").replaceChildren(node("option", "Choose a specialty")); el("doctor-specialty").firstChild.value = "";
      data.specialties.forEach(s => { const option = bi("option", s, `${spBn(s)} (${s})`); option.value = s; el("doctor-specialty").append(option); });
      el("catalogue-note").textContent = ["trained_model_config", "hf_saved_model_config"].includes(data.label_source) ? "Specialty names checked against the saved model config." : "Catalogue labels are loaded from the supplied mapping; matching with the trained model is not yet verified.";
      if (state.specialty) { el("doctor-specialty").value = state.specialty; await loadDoctors(state.specialty); }
    } catch (error) { message("doctor-error", error.message); }
  }
  async function loadDoctors(specialty) {
    const epoch = ++state.doctorEpoch; message("doctor-error", "");
    state.doctors = []; el("doctor-count").textContent = "";
    el("doctor-list").replaceChildren(node("p", specialty ? "Loading fictional profiles…" : "Choose a specialty to see fictional doctors.", "empty-note"));
    if (!specialty) return;
    try {
      const data = await json("/api/demo/doctors?specialty=" + encodeURIComponent(specialty));
      if (epoch !== state.doctorEpoch) return;
      state.doctors = data.doctors;
      el("doctor-count").textContent = `${data.doctors.length} fictional profiles`;
      el("doctor-list").replaceChildren(...data.doctors.map((d, i) => {
        const card = node("article", null, "doctor-card");
        card.append(node("span", `DEMO PROFILE · ${String(i + 1).padStart(2, "0")}`, "choice-index"), node("h4", d.doctor_name), node("span", d.specialty, "specialty-tag"), node("p", d.qualification));
        const meta = node("div", null, "doctor-meta"); meta.append(node("span", `${d.years_of_experience} years · Fictional experience`), node("strong", money(d.consultation_fee) + " / consultation"));
        card.append(meta, node("p", d.fictional_hospital_name, "hospital-affiliation"), node("p", d.fictional_hospital_address, "demo-address"), button("View profile & demo slots ↗", () => openBooking(d.doctor_id), "appointment-action"));
        return card;
      }));
    } catch (error) { if (epoch === state.doctorEpoch) { message("doctor-error", error.message); el("doctor-list").replaceChildren(); } }
  }
  el("doctor-specialty").addEventListener("change", () => loadDoctors(el("doctor-specialty").value));
  document.addEventListener("careroute:prediction", async event => {
    state.specialty = event.detail.specialty; state.summary = event.detail.summary || null;
    sayIn("care-context", `Suggested: ${state.specialty}. Tap "Hospitals near me" to find ${state.specialty} care you can call.`, `পরামর্শ: ${spBn(state.specialty)}। "আমার কাছের হাসপাতাল" চাপুন, কাছের ${spBn(state.specialty)} খুঁজে কল করুন।`);
    if (state.origin) searchHospitals(state.origin, state.originLabel, state.originLabelBn);
    if (state.catalogue) { el("doctor-specialty").value = state.specialty; await loadDoctors(state.specialty); }
  });
  document.addEventListener("careroute:prediction-cleared", () => { state.specialty = null; state.summary = null; sayIn("care-context", "Get a suggestion above first, or search for any hospital near you.", "আগে উপরে পরামর্শ নিন, অথবা কাছের যেকোনো হাসপাতাল খুঁজুন।"); });

  function updateTimes() {
    const day = el("booking-date").value;
    el("booking-time").replaceChildren(node("option", "Choose a time")); el("booking-time").firstChild.value = "";
    state.slots.filter(s => s.starts_at.startsWith(day) && day).forEach(s => {
      const option = node("option", times.format(new Date(s.starts_at)) + (s.available ? "" : " · Requested")); option.value = s.starts_at; option.disabled = !s.available; el("booking-time").append(option);
    });
  }
  async function loadSlots(doctorId, epoch) {
    const data = await json(`/api/demo/doctors/${encodeURIComponent(doctorId)}/availability`);
    if (epoch !== state.bookingEpoch) return;
    state.slots = data.slots;
    el("booking-date").replaceChildren(node("option", "Choose a date")); el("booking-date").firstChild.value = "";
    const days = [...new Set(data.slots.map(s => s.starts_at.slice(0, 10)))];
    days.forEach(day => { const option = node("option", dates.format(new Date(day + "T12:00:00+06:00"))); option.value = day; el("booking-date").append(option); });
    updateTimes(); el("request-appointment").disabled = false;
  }
  async function openBooking(id) {
    const epoch = ++state.bookingEpoch; state.selected = id;
    el("booking-form").reset(); el("booking-form").hidden = false; el("booking-success").hidden = true;
    el("booking-title").textContent = "Loading fictional profile…"; el("booking-profile").replaceChildren(); message("booking-error", "");
    el("request-appointment").disabled = true;
    // Offer to share the symptom summary only when there is one; never ticked by default.
    const share = el("share-consent-row");
    if (share) {
      share.hidden = state.appointmentMode === "demo" || !state.summary; el("share-summary").checked = false;
      const s = state.summary;
      if (s) sayIn("share-preview", `“${s.english}” · ${s.specialty}${s.urgency === "urgent" ? " · urgent" : ""}`, `“${s.bangla || s.english}” · ${spBn(s.specialty)}${s.urgency === "urgent" ? " · জরুরি" : ""}`);
      el("share-preview").hidden = state.appointmentMode === "demo" || !s;
    }
    if (!el("booking-dialog").open) el("booking-dialog").showModal();
    try {
      const [doctor] = await Promise.all([json("/api/demo/doctors/" + encodeURIComponent(id)), loadSlots(id, epoch)]);
      if (epoch !== state.bookingEpoch) return;
      el("booking-title").textContent = doctor.doctor_name;
      el("booking-profile").append(node("span", doctor.specialty, "specialty-tag"), node("p", doctor.qualification), node("p", `${doctor.years_of_experience} years of fictional experience · ${money(doctor.consultation_fee)}`), node("p", doctor.fictional_hospital_name), node("p", doctor.fictional_hospital_address, "demo-address"));
    } catch (error) { if (epoch === state.bookingEpoch) { message("booking-error", error.message); el("request-appointment").disabled = true; } }
  }
  el("booking-date").addEventListener("change", updateTimes);
  el("close-booking").addEventListener("click", () => { if (!state.bookingBusy) el("booking-dialog").close(); });
  el("booking-dialog").addEventListener("cancel", event => { if (state.bookingBusy) event.preventDefault(); });
  el("booking-dialog").addEventListener("close", () => { ++state.bookingEpoch; });
  el("booking-form").addEventListener("submit", async event => {
    event.preventDefault(); if (state.bookingBusy) return;
    message("booking-error", ""); state.bookingBusy = true; el("request-appointment").disabled = true; el("close-booking").disabled = true;
    el("request-appointment").textContent = tx("Submitting demo request…", "ডেমো অনুরোধ পাঠানো হচ্ছে…");
    try {
      const data = await json("/api/demo/appointments", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(Object.assign({ doctor_id: state.selected, slot: el("booking-time").value, patient_name: el("patient-name").value, phone: el("patient-phone").value, demo_acknowledged: el("demo-consent").checked },
        state.appointmentMode !== "demo" && state.summary && el("share-summary")?.checked ? { share_summary: true, summary_en: state.summary.english.slice(0, 2000), summary_bn: (state.summary.bangla || "").slice(0, 2000), suggested_specialty: state.summary.specialty, urgency: state.summary.urgency || "" } : {})) });
      el("booking-form").hidden = true; el("booking-success").hidden = false;
      const a = data.appointment;
      if (data.persisted === false) {
        el("booking-success").replaceChildren(
          bi("strong", "Demo request completed", "ডেমো অনুরোধ সম্পন্ন হয়েছে"),
          node("p", a.doctor_name),
          node("p", `${dates.format(new Date(a.slot))}, ${times.format(new Date(a.slot))} · Bangladesh time`),
          bi("p", "Nothing was saved or sent to a doctor. This time is not reserved.", "কিছু সংরক্ষণ করা হয়নি বা ডাক্তারকে পাঠানো হয়নি। এই সময়টি বুক করা হয়নি।"),
          node("p", notice),
          button(tx("Done", "শেষ করুন"), () => el("booking-dialog").close()));
      } else {
        el("booking-success").replaceChildren(node("strong", "Requested · Demo only"), node("p", `${dates.format(new Date(a.slot))}, ${times.format(new Date(a.slot))} · Bangladesh time`), node("p", `Reference: ${a.appointment_id}`), node("p", notice), button("View my demo requests", () => { el("booking-dialog").close(); loadMyAppointments(); }));
      }
      el("patient-name").value = ""; el("patient-phone").value = "";
    } catch (error) { message("booking-error", error.message + (state.appointmentMode === "demo" ? " This demo does not save requests; you can try again." : " If the connection timed out, check My demo requests before submitting again.")); try { await loadSlots(state.selected, state.bookingEpoch); } catch { /* Preserve the original error. */ } }
    finally { state.bookingBusy = false; el("close-booking").disabled = false; el("request-appointment").disabled = false; el("request-appointment").textContent = tx("Send demo appointment ↗", "ডেমো অ্যাপয়েন্টমেন্ট পাঠান ↗"); }
  });
  async function loadMyAppointments() {
    el("my-appointments").hidden = false;
    try {
      const data = await json("/api/demo/appointments/my");
      el("appointment-list").replaceChildren(...(data.appointments.length ? data.appointments.map(a => {
        const row = node("article", null, "appointment-row");
        const STATUS = { requested: ["Waiting for the hospital", "হাসপাতালের উত্তরের অপেক্ষায়"], confirmed: ["Confirmed by the hospital", "হাসপাতাল নিশ্চিত করেছে"], declined: ["Declined by the hospital", "হাসপাতাল নিতে পারছে না"], cancelled: ["Cancelled", "বাতিল"] }[a.status] || [a.status, a.status];
        row.classList.add("status-" + a.status);
        row.append(bi("strong", `${STATUS[0]} · Demo`, `${STATUS[1]} · ডেমো`, "appointment-status"), node("h4", a.doctor_name), node("p", `${a.specialty} · ${dates.format(new Date(a.slot))} · ${times.format(new Date(a.slot))} Bangladesh time`), node("p", `${a.patient_name} · ${a.phone}`), node("small", a.appointment_id));
        if (a.status !== "cancelled") row.append(button("Cancel demo request", async () => {
          try { await json(`/api/demo/appointments/${encodeURIComponent(a.appointment_id)}/cancel`, { method: "POST" }); await loadMyAppointments(); }
          catch (error) { message("doctor-error", error.message); }
        }));
        return row;
      }) : [node("p", "No demo requests in this browser yet.", "empty-note")]));
      el("my-appointments").scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (error) { message("doctor-error", error.message); }
  }
  // Used by the AI booking assistant (agent.js): open the normal booking form with the
  // assistant's doctor and time already chosen. The patient still enters their details and confirms.
  window.ShebaBooking = {
    async open(doctorId, slot) {
      await openBooking(doctorId);
      if (slot && state.slots.some(s => s.starts_at === slot && s.available)) {
        el("booking-date").value = slot.slice(0, 10); updateTimes(); el("booking-time").value = slot;
      }
    },
  };
  el("show-my-appointments").addEventListener("click", loadMyAppointments);
  el("refresh-appointments").addEventListener("click", loadMyAppointments);
})();
