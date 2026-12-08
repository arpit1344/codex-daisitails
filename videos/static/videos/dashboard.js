let data = null;
let loading = false;
const labels = { uploaded: 'Videos uploaded', published: 'Published videos', drafts: 'Draft videos', views: 'Total views',
  opens: 'Watch-link opens', play_clicks: 'Play-button clicks', unique_viewers: 'Unique viewers', likes: 'Total likes' };
const number = value => value == null ? '—' : Number(value).toLocaleString();
const cell = (row, text) => { const td = document.createElement('td'); td.textContent = text; row.append(td); return td; };
function render() {
  const totals = document.querySelector('#totals');
  totals.replaceChildren();
  for (const [key, label] of Object.entries(labels)) {
    const card = document.createElement('article'); card.className = 'stat';
    const title = document.createElement('span'); title.textContent = label;
    const value = document.createElement('strong'); value.textContent = number(data.totals[key]);
    card.append(title, value); totals.append(card);
  }
  const query = document.querySelector('#search').value.trim().toLowerCase();
  const sort = document.querySelector('#sort').value;
  const videos = data.videos.filter(video => video.title.toLowerCase().includes(query));
  if (sort !== 'newest') videos.sort((a, b) => (b.metrics[sort] || 0) - (a.metrics[sort] || 0));
  const body = document.querySelector('#videos'); body.replaceChildren();
  for (const video of videos) {
    const row = document.createElement('tr'); const title = cell(row, '');
    const link = document.createElement('a'); link.href = video.watch_url; link.textContent = video.title;
    link.target = '_blank'; link.rel = 'noopener';
    const date = document.createElement('small'); date.textContent = new Date(video.created_at).toLocaleString();
    title.append(link, date);
    const state = document.createElement('span'); state.className = 'status' + (video.is_published ? ' live' : '');
    state.textContent = video.is_published ? 'Published' : 'Draft'; cell(row, '').append(state);
    for (const key of ['views', 'opens', 'play_clicks', 'unique_viewers', 'likes', 'dislikes']) {
      cell(row, data.error ? '—' : number(video.metrics[key] || 0));
    }
    body.append(row);
  }
  document.querySelector('#empty').hidden = videos.length !== 0;
}
async function refresh() {
  if (loading) return; loading = true;
  document.querySelector('#refresh').disabled = true;
  const error = document.querySelector('#error');
  try {
    const response = await fetch('/dashboard/data/', { headers: { Accept: 'application/json' }, cache: 'no-store' });
    if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) throw new Error('Sign in to admin and refresh this dashboard.');
    data = await response.json(); render(); error.textContent = data.error; error.hidden = !data.error;
    document.querySelector('#updated').textContent = data.updated_at ? 'Updated ' + new Date(data.updated_at).toLocaleTimeString() + ' · refreshes every 30 seconds' : 'Live analytics unavailable';
  } catch (cause) { error.hidden = false; error.textContent = cause.message || 'Could not load statistics. Try refreshing.'; }
  finally { loading = false; document.querySelector('#refresh').disabled = false; }
}
document.querySelector('#refresh').addEventListener('click', refresh);
document.querySelector('#search').addEventListener('input', () => { if (data) render(); });
document.querySelector('#sort').addEventListener('change', () => { if (data) render(); });
document.querySelector('#export').addEventListener('click', () => {
  if (!data) return;
  const quote = value => '"' + String(value ?? '').replace(/^[=+@\-\t\r]/, "'$&").replaceAll('"', '""') + '"';
  const keys = ['views', 'opens', 'play_clicks', 'unique_viewers', 'likes', 'dislikes'];
  const rows = [['Title', 'URL', 'Published', ...keys], ...data.videos.map(video => [video.title, video.watch_url, video.is_published,
    ...keys.map(key => data.error ? '' : (video.metrics[key] || 0))])];
  const url = URL.createObjectURL(new Blob(['\uFEFF' + rows.map(row => row.map(quote).join(',')).join('\r\n')], { type: 'text/csv;charset=utf-8' }));
  const link = document.createElement('a'); link.href = url; link.download = 'video-tales-statistics.csv'; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
void refresh(); setInterval(() => { if (!document.hidden) void refresh(); }, 30000);
