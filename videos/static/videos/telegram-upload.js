const form = document.querySelector('#upload');
const status = document.querySelector('#status');
const publish = document.querySelector('#publish');
const uploadButton = form.querySelector('[type="submit"]');
const app = window.Telegram?.WebApp;
let pending = null;
let automaticThumbnail = null;
let previewUrl = null;
let selection = 0;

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

function showThumbnail(file) {
  const preview = document.querySelector('#thumbnail-preview');
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = file ? URL.createObjectURL(file) : null;
  preview.hidden = !file;
  if (previewUrl) preview.src = previewUrl;
  else preview.removeAttribute('src');
}

form.elements.video.addEventListener('change', () => {
  const current = ++selection;
  pending = null;
  publish.hidden = true;
  publish.disabled = false;
  uploadButton.disabled = !app?.initData;
  document.querySelector('#watch').hidden = true;
  automaticThumbnail = null;
  const file = form.elements.video.files[0];
  if (!file) return;
  showThumbnail(form.elements.thumbnail.files[0]);
  status.textContent = 'Picking a thumbnail from your video…';
  automaticThumbnail = pickThumbnail(file);
  automaticThumbnail.then(thumbnail => {
    if (current !== selection) return;
    if (!form.elements.thumbnail.files[0]) showThumbnail(thumbnail);
    status.textContent = 'Thumbnail ready. You can upload your video.';
  }).catch(error => {
    if (current === selection && !form.elements.thumbnail.files[0]) status.textContent = error.message;
  });
});
form.elements.thumbnail.addEventListener('change', () => {
  const custom = form.elements.thumbnail.files[0];
  if (custom) showThumbnail(custom);
  else automaticThumbnail?.then(showThumbnail).catch(() => {});
});

app?.ready();
if (!app?.initData) {
  uploadButton.disabled = true;
  status.textContent = 'Open this page from your Telegram bot.';
}

async function action(step, fields) {
  const body = new FormData();
  body.set('csrfmiddlewaretoken', form.elements.csrfmiddlewaretoken.value);
  body.set('init_data', app.initData);
  body.set('action', step);
  for (const [name, value] of Object.entries(fields)) body.set(name, value);
  const response = await fetch(form.action, { method: 'POST', body });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'Request failed.');
  return result;
}

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  uploadButton.disabled = true;
  const inputs = [...form.querySelectorAll('input:not([type="hidden"])')];
  inputs.forEach(input => { input.disabled = true; });
  try {
    if (!pending) {
      const video = form.elements.video.files[0];
      if (!video) throw new Error('Choose a video first.');
      if (video.size > Number(form.dataset.maxBytes)) throw new Error('Choose a video up to 500 MB.');
      const thumbnail = form.elements.thumbnail.files[0] || await (automaticThumbnail || pickThumbnail(video));
      if (thumbnail.size > 5 * 1024 * 1024) throw new Error('Choose a thumbnail up to 5 MiB.');
      const upload = await action('start', {
        filename: video.name, size: video.size, title: form.elements.title.value,
      });
      status.textContent = 'Uploading video. Keep this page open.';
      const response = await fetch(upload.url, {
        method: 'PUT', headers: { 'Content-Type': upload.type }, body: video,
      });
      if (!response.ok) throw new Error('Video upload failed. Try again.');
      pending = { ticket: upload.ticket, thumbnail };
    }
    await action('finish', pending);
    status.textContent = 'Draft saved. You can publish it now or review it in Django admin.';
    publish.hidden = false;
  } catch (error) {
    status.textContent = error.message;
    uploadButton.disabled = false;
    inputs.forEach(input => { input.disabled = false; });
  }
});

publish.addEventListener('click', async () => {
  publish.disabled = true;
  try {
    const result = await action('publish', { ticket: pending.ticket });
    const watch = document.querySelector('#watch');
    watch.href = result.link;
    watch.hidden = false;
    status.textContent = 'Published. Preparing your video preview and link; they will arrive in your bot chat shortly.';
  } catch (error) {
    status.textContent = error.message;
    publish.disabled = false;
  }
});
