// Protocol-only fixtures: no real audio, translations or predictions are generated here.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { JSDOM, VirtualConsole } = require('jsdom');
const root = path.resolve(__dirname, '..');
const hosted = process.argv.includes('--hosted');
const errors = [];
const consoleBridge = new VirtualConsole();
consoleBridge.on('jsdomError', e => errors.push(e.message));
const dom = new JSDOM(fs.readFileSync(path.join(root, 'frontend/symptoms.html'), 'utf8'), {
  url: 'http://localhost/symptoms', runScripts: 'outside-only', virtualConsole: consoleBridge,
});
const w = dom.window, $ = id => w.document.getElementById(id), requests = [];
w.AbortSignal = AbortSignal;
Object.defineProperty(w, 'isSecureContext', { value: true });
Object.defineProperty(w.navigator, 'mediaDevices', { value: { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }) } });
w.MediaRecorder = class extends w.EventTarget {
  static isTypeSupported() { return true; }
  constructor() { super(); this.state = 'inactive'; this.mimeType = 'audio/webm'; }
  start() { this.state = 'recording'; }
  stop() {
    this.state = 'inactive';
    const data = new w.Event('dataavailable'); data.data = new w.Blob(['test fixture only']);
    this.dispatchEvent(data); this.dispatchEvent(new w.Event('stop'));
  }
};
w.fetch = async (url, options = {}) => {
  requests.push(url);
  if (url === '/api/health') return { ok: true, json: async () => ({ ready: false, status: 'degraded', models: {
    speech: { status: 'ready', message: 'Fixture service' }, classifier: { status: 'ready', message: 'Fixture service' },
    text_translation: { status: 'error', message: 'Fixture deliberately unavailable' },
  } }) };
  if (url === '/api/transcribe') {
    assert.ok(options.body instanceof w.FormData);
    if (hosted) return { ok: true, status: 202, json: async () => ({ job_id: 'a'.repeat(48), status: 'queued' }) };
    return { ok: true, json: async () => ({ english_text: 'My ear hurts.', target_language: 'en', requires_review: true, review_hints: ['Protocol fixture only'] }) };
  }
  if (hosted && url === '/api/inference-jobs/' + 'a'.repeat(48)) return { ok: true, status: 200, json: async () => ({ english_text: 'My ear hurts.', requires_review: true, review_hints: ['Transport fixture only'] }) };
  throw Error('Unexpected request; this test must never request predictions: ' + url);
};
const wait = async predicate => { const start = Date.now(); while (!predicate()) { if (Date.now() - start > 6000) throw Error('Timed out'); await new Promise(r => setTimeout(r, 5)); } };
(async () => {
  w.eval(fs.readFileSync(path.join(root, 'frontend/app.js'), 'utf8'));
  await wait(() => $('health-text').textContent.includes('attention'));
  w.document.querySelector('[data-mode=voice]').click();
  $('record-button').click(); await wait(() => $('record-label').textContent.includes('Recording'));
  $('record-button').click();
  assert.equal($('transcribe-audio').disabled, false);
  $('transcribe-audio').click(); await wait(() => !$('review-section').hidden);
  assert.equal($('review-input').value, 'My ear hurts.');
  assert.equal($('translation-confirmed').checked, false);
  assert.equal($('predict-button').disabled, true);
  assert.equal($('bangla-transcript-section'), null);
  assert.equal(requests.includes('/api/translate'), false);
  assert.equal(requests.includes('/api/predict'), false);
  if (hosted) assert.ok(requests.some(url => url.startsWith('/api/inference-jobs/')));
  $('translation-confirmed').checked = true;
  $('translation-confirmed').dispatchEvent(new w.Event('change'));
  assert.equal($('predict-button').disabled, false);
  $('review-input').value = 'My left ear hurts.';
  $('review-input').dispatchEvent(new w.Event('input'));
  assert.equal($('translation-confirmed').checked, false);
  assert.equal($('predict-button').disabled, true);
  assert.equal(errors.length, 0, errors.join('\n'));
  console.log('Voice DOM protocol passed: microphone -> English review, independent of text translator; confirmation required; edits clear confirmation. Audio quality is untested.');
})().catch(e => { console.error(e); process.exitCode = 1; }).finally(() => w.close());
