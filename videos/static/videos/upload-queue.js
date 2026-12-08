// Run files sequentially and isolate per-file failures, preserving successful work.
window.VideoUploadQueue = async function (entries, worker, report = () => {}) {
  let completed = 0;
  let failed = 0;
  for (let index = 0; index < entries.length; index += 1) {
    const entry = entries[index];
    entry.error = '';
    report(entry, index, entries.length);
    try {
      await worker(entry);
      completed += 1;
    } catch (error) {
      entry.error = error.message || 'Upload failed. Retry this file.';
      failed += 1;
    }
    report(entry, index, entries.length);
  }
  return { completed, failed };
};
