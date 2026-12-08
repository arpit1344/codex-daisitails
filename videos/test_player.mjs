import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { runInNewContext } from 'node:vm';
import { test } from 'node:test';

const source = await readFile(new URL('./static/videos/edge-player.js', import.meta.url), 'utf8');
function setup(error = null) {
  const button = new EventTarget(); button.hidden = false;
  const video = new EventTarget(); video.error = error; video.calls = 0; video.reloads = 0;
  video.play = () => { video.calls++; return Promise.resolve(); };
  video.load = () => { video.reloads++; video.error = null; };
  const status = { textContent: '' };
  const elements = { '#edge-play': button, '#edge-player': video, '#playback-status': status };
  runInNewContext(source, { document: { querySelector: selector => elements[selector] || null },
    navigator: {}, CustomEvent, Promise });
  return { button, video, status };
}
test('play remains in the click gesture and does not invoke later ad handlers', () => {
  const { button, video } = setup();
  let ad = false; let counted = 0;
  button.addEventListener('click', () => { ad = true; });
  video.addEventListener('vt-play-click', () => { counted++; });
  const event = new Event('click', { cancelable: true });
  button.dispatchEvent(event);
  assert.equal(video.calls, 1);
  assert.equal(counted, 1);
  assert.equal(event.defaultPrevented, true);
  assert.equal(ad, false);
});
test('a previous media error is retried instead of navigating to the same page', () => {
  const { button, video } = setup({ code: 2 });
  button.dispatchEvent(new Event('click', { cancelable: true }));
  assert.equal(video.reloads, 1);
  assert.equal(video.calls, 1);
  video.dispatchEvent(new Event('playing'));
  assert.equal(button.hidden, true);
});
