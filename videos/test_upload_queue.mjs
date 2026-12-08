import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { runInNewContext } from 'node:vm';
import { test } from 'node:test';

const scope = { window: {} };
runInNewContext(await readFile(new URL('./static/videos/upload-queue.js', import.meta.url), 'utf8'), scope);

test('bulk queue isolates a failed file and retains completed work for retry', async () => {
  const files = [{ name: 'one' }, { name: 'two' }, { name: 'three' }];
  const calls = [];
  const first = await scope.window.VideoUploadQueue(files, async file => {
    calls.push(file.name);
    if (file.name === 'two') throw new Error('Network failed');
    file.draft = true;
  });
  assert.equal(first.completed, 2);
  assert.equal(first.failed, 1);
  assert.deepEqual(calls, ['one', 'two', 'three']);
  assert.equal(files[1].error, 'Network failed');
  const second = await scope.window.VideoUploadQueue(files.filter(file => !file.draft), async file => {
    calls.push(file.name); file.draft = true;
  });
  assert.equal(second.completed, 1);
  assert.deepEqual(calls, ['one', 'two', 'three', 'two']);
  assert.equal(files[1].error, '');
});
