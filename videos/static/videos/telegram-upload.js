const form = document.querySelector('#upload');
const status = document.querySelector('#status');
const publish = document.querySelector('#publish');
const uploadButton = form.querySelector('[type="submit"]');
const app = window.Telegram?.WebApp;
let pending = null;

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
  try {
    if (!pending) {
      const video = form.elements.video.files[0];
      const thumbnail = form.elements.thumbnail.files[0];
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
  }
});

publish.addEventListener('click', async () => {
  publish.disabled = true;
  try {
    const result = await action('publish', { ticket: pending.ticket });
    const watch = document.querySelector('#watch');
    watch.href = result.link;
    watch.hidden = false;
    status.textContent = 'Published. Check your bot chat for the thumbnail and link.';
  } catch (error) {
    status.textContent = error.message;
    publish.disabled = false;
  }
});
