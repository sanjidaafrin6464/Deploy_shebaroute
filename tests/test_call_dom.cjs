// Protocol fixtures only: checks the simulated phone page, not the agent, audio or predictions.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { JSDOM } = require('jsdom');
const root = path.resolve(__dirname, '..');
const dom = new JSDOM(fs.readFileSync(path.join(root, 'frontend/call.html'), 'utf8'), { url: 'http://localhost/call', runScripts: 'outside-only' });
const w = dom.window, $ = id => w.document.getElementById(id), sent = [];
w.AbortSignal = AbortSignal;
w.HTMLMediaElement.prototype.play = () => Promise.reject(new Error('no audio here'));
w.HTMLMediaElement.prototype.pause = () => {};
const reply = (text, expects, keys, extra = {}) => ({ say: [{ id: 'x', bn: text, en: text, audio: null }], expects, keys, stage: 's', outcome: '', sms: [], trace: [], call_token: 't' + sent.length, ...extra });
let next, release;
w.fetch = async (url, options) => {
  sent.push({ url, body: options.body });
  if (release) await release;
  return next.error ? { ok: false, json: async () => ({ error: { message: next.error, code: next.code } }) } : { ok: true, json: async () => next };
};
const wait = async test => { const start = Date.now(); while (!test()) { if (Date.now() - start > 4000) throw Error('Timed out'); await new Promise(r => setTimeout(r, 5)); } };
const key = k => w.document.querySelector(`[data-key="${k}"]`);
(async () => {
  w.eval(fs.readFileSync(path.join(root, 'frontend/call.js'), 'utf8'));
  assert.equal(w.document.querySelectorAll('.keypad button').length, 12);
  assert.ok(key('1').disabled && $('hangup-button').disabled && !$('call-button').disabled);
  next = reply('consent', 'keypress', ['1', '2']); $('call-button').click(); await wait(() => !key('1').disabled);
  assert.ok(key('1').classList.contains('wanted') && $('speak-button').disabled && $('type-input').disabled);  // nothing can be said before consent
  next = reply('problem', 'speech', []); let open; release = new Promise(r => { open = r; });
  key('1').click(); key('1').click(); open(); release = null; await wait(() => !$('type-input').disabled);
  assert.equal(sent.length, 2);  // a double press sends one turn
  assert.equal(sent[1].body.get('digit'), '1');
  next = { error: 'Server said no' }; $('type-input').value = 'কাশি'; $('type-form').dispatchEvent(new w.Event('submit', { cancelable: true }));
  await wait(() => !$('call-error').hidden && !$('type-input').disabled);  // an error leaves the call open to retry
  assert.equal(w.document.querySelectorAll('#transcript .caller').length, 1);  // words that never arrived are not shown as said
  assert.ok(w.document.querySelector('.phone #call-error'));  // the error is on the phone, where the caller is looking
  next = reply('<img src=x>', 'keypress', ['9'], { outcome: 'urgent' }); $('type-input').value = 'কাশি'; $('type-form').dispatchEvent(new w.Event('submit', { cancelable: true }));
  await wait(() => !key('9').disabled);
  assert.ok(w.document.querySelector('.phone.urgent')); assert.equal(w.document.querySelector('#transcript img'), null);
  $('hangup-button').click();
  assert.equal(sent.at(-1).url, '/api/voice/end'); assert.ok(key('9').disabled && !$('call-button').disabled);
  next = reply('consent', 'keypress', ['1', '2']); $('call-button').click(); await wait(() => !key('1').disabled);
  next = { error: 'gone', code: 'invalid_call' }; key('1').click(); await wait(() => !$('call-button').disabled);
  assert.ok(key('1').disabled && /cut off/.test($('call-error').textContent));  // a lost call ends clearly
  console.log('Call page protocol passed: consent before speech, one turn per press, retry after errors, urgent state, hang up.');
})().catch(e => { console.error(e); process.exitCode = 1; }).finally(() => w.close());
