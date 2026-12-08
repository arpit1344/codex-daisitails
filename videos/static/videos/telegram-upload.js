const form = document.querySelector('#upload');
const status = document.querySelector('#status');
const publish = document.querySelector('#publish');
const uploadButton = form.querySelector('[type="submit"]');
const app = window.Telegram?.WebApp;
let entries = [];
let busy = false;
app?.ready();
async function pickThumbnail(file) {
  return new Promise((resolve, reject) => {
    const video = document.createElement('video');
    const url = URL.createObjectURL(file);
    video.muted = true;
    video.playsInline = true;
    video.preload = 'auto';
    let finished = false;
    const timer = setTimeout(() => finish(new Error('Could not read this video. Add a custom thumbnail or use MP4 (H.264).')), 25000);
    function finish(error, file) {
      if (finished) return;
      finished = true;
      clearTimeout(timer);
      video.removeAttribute('src');
      video.load();
      URL.revokeObjectURL(url);
      if (error) reject(error);
      else resolve(file);
    }
    function capture() {
      if (finished) return;
      try {
        if (!video.videoWidth || !video.videoHeight) throw new Error('Video has no readable frame. Add a custom thumbnail.');
        const canvas = document.createElement('canvas');
        const scale = Math.min(1, 1280 / video.videoWidth, 720 / video.videoHeight);
        canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
        canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
        canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
        canvas.toBlob(blob => {
          if (!blob) finish(new Error('Could not generate a thumbnail. Add a custom image.'));
          else finish(null, new File([blob], 'video-thumbnail.jpg', { type: 'image/jpeg' }));
        }, 'image/jpeg', .85);
      } catch (error) { finish(error); }
    }
    video.addEventListener('loadeddata', () => {
      const time = Number.isFinite(video.duration) ? Math.min(1, video.duration / 3) : 0;
      if (time > 0) video.currentTime = time;
      else capture();
    }, { once: true });
    video.addEventListener('seeked', capture, { once: true });
    video.addEventListener('error', () => finish(new Error('This browser cannot read the video. Add a custom thumbnail or use MP4 (H.264).')), { once: true });
    video.src = url;
  });
}


function controls() {
  uploadButton.disabled = busy || !app?.initData || !entries.some(entry => !entry.draft || entry.error);
  publish.hidden = !entries.some(entry => entry.draft && !entry.published);
  publish.disabled = busy;
  form.elements.video.disabled = busy;
  document.querySelector('#auto-publish').disabled = busy;
  for (const entry of entries) {
    entry.title.disabled = busy || Boolean(entry.ticket);
    entry.custom.disabled = busy || entry.draft;
  }
}
form.elements.video.addEventListener('change', () => {
  for (const entry of entries) if (entry.previewUrl) URL.revokeObjectURL(entry.previewUrl);
  entries = [...form.elements.video.files].map((file, index) => {
    const row = document.createElement('section');
    row.style.cssText = 'padding:1rem;margin:1rem 0;border:1px solid #aaa;border-radius:8px';
    const name = document.createElement('p'); name.textContent = file.name + ' · ' + (file.size / 1e6).toFixed(1) + ' MB';
    const label = document.createElement('label'); label.textContent = 'Video title ';
    const title = document.createElement('input'); title.type = 'text'; title.maxLength = 200; title.required = true;
    const base = file.name.replace(/\.[^.]+$/, '').replaceAll('_', ' ').trim();
    title.value = /\p{L}/u.test(base) ? base.slice(0, 200) : 'Video ' + (index + 1);
    title.style.cssText = 'display:block;width:100%;box-sizing:border-box;margin:.5rem 0'; label.append(title);
    const customLabel = document.createElement('label'); customLabel.textContent = 'Custom thumbnail (optional) ';
    const custom = document.createElement('input'); custom.type = 'file'; custom.accept = 'image/*'; customLabel.append(custom);
    const preview = document.createElement('img'); preview.hidden = true; preview.alt = 'Video thumbnail';
    preview.style.cssText = 'max-width:100%;max-height:160px;margin-top:.5rem';
    const progress = document.createElement('p'); progress.setAttribute('role', 'status'); progress.textContent = 'Ready';
    const link = document.createElement('a'); link.hidden = true; link.textContent = 'Watch video'; link.target = '_blank'; link.rel = 'noopener';
    row.append(name, label, customLabel, preview, progress, link);
    return { file, title, custom, preview, progress, link, row, stage: 'Ready', draft: false, published: false, error: '' };
  });
  document.querySelector('#upload-items').replaceChildren(...entries.map(entry => entry.row));
  status.textContent = entries.length + ' video(s) selected. Review the titles, then upload.';
  controls();
});
async function action(step, fields) {
  const body = new FormData();
  body.set('csrfmiddlewaretoken', form.elements.csrfmiddlewaretoken.value);
  body.set('init_data', app.initData); body.set('action', step);
  for (const [name, value] of Object.entries(fields)) body.set(name, value);
  const response = await fetch(form.action, { method: 'POST', body });
  if (!response.headers.get('content-type')?.includes('application/json')) throw new Error('Server unavailable. Retry, or reopen this page from the bot if your session expired.');
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'Request failed.');
  return result;
}
function stage(entry, text) { entry.stage = text; entry.progress.textContent = text; }
async function upload(entry) {
  if (entry.draft) return;
  if (!entry.title.value.trim()) throw new Error('Enter a title.');
  if (entry.file.size > Number(form.dataset.maxBytes)) throw new Error('This video exceeds 500 MB.');
  if (!/\.(mp4|webm|ogv)$/i.test(entry.file.name)) throw new Error('Choose MP4, WebM or OGV.');
  const custom = entry.custom.files[0];
  if (custom) entry.thumbnail = custom;
  if (!entry.thumbnail) { stage(entry, 'Picking thumbnail…'); entry.thumbnail = await pickThumbnail(entry.file); }
  if (entry.thumbnail.size > 5 * 1024 * 1024) throw new Error('Choose a thumbnail up to 5 MiB.');
  if (entry.previewUrl) URL.revokeObjectURL(entry.previewUrl);
  entry.previewUrl = URL.createObjectURL(entry.thumbnail); entry.preview.src = entry.previewUrl; entry.preview.hidden = false;
  if (!entry.ticket) {
    const signed = await action('start', { filename: entry.file.name, size: entry.file.size, title: entry.title.value.trim() });
    entry.ticket = signed.ticket; entry.uploadUrl = signed.url; entry.type = signed.type;
  }
  if (!entry.uploaded) {
    stage(entry, 'Uploading video…');
    const response = await fetch(entry.uploadUrl, { method: 'PUT', headers: { 'Content-Type': entry.type }, body: entry.file });
    if (!response.ok) {
      if (response.status === 403) { entry.ticket = null; entry.uploadUrl = null; }
      throw new Error('Video upload failed. Retry this file.');
    }
    entry.uploaded = true;
  }
  stage(entry, 'Saving draft…');
  await action('finish', { ticket: entry.ticket, thumbnail: entry.thumbnail });
  entry.draft = true; stage(entry, 'Draft saved');
}
async function publishOne(entry) {
  if (entry.published) return;
  stage(entry, 'Publishing…');
  const result = await action('publish', { ticket: entry.ticket });
  entry.published = true; entry.link.href = result.link; entry.link.hidden = false;
  stage(entry, 'Published · preview/link queued for Telegram');
}
async function run(publishOnly) {
  if (busy || !app?.initData) return;
  const selected = entries.filter(entry => publishOnly ? entry.draft && !entry.published : !entry.draft || entry.error);
  if (!selected.length) return;
  const auto = document.querySelector('#auto-publish').checked;
  busy = true; controls();
  try {
    const result = await window.VideoUploadQueue(selected, async entry => {
      if (!publishOnly) await upload(entry);
      if (publishOnly || auto) await publishOne(entry);
    }, (entry, index, total) => {
      status.textContent = (index + 1) + ' / ' + total + ' · ' + entry.file.name;
      if (entry.error) entry.progress.textContent = entry.error;
    });
    status.textContent = result.completed + ' completed, ' + result.failed + ' failed. ' +
      (result.failed ? 'Retry keeps successful uploads.' : (auto || publishOnly ? 'Check your bot for previews and links.' : 'Publish saved drafts when ready.'));
  } finally { busy = false; controls(); }
}
form.addEventListener('submit', event => { event.preventDefault(); void run(false); });
publish.addEventListener('click', () => { void run(true); });
controls();
if (!app?.initData) status.textContent = 'Open this page from your authorized Telegram bot.';
