let loading = false;
const requestedAds = new Set();
let adLibrary = false;
function banners(enabled) {
  for (const [id, zone] of [['ad-top', 1137817], ['ad-bottom', 1137815]]) {
    const container = document.getElementById(id);
    container.hidden = !enabled;
    if (enabled && !requestedAds.has(zone)) {
      window.adsbyjuicy = window.adsbyjuicy || [];
      window.adsbyjuicy.push({ adzone: zone }); requestedAds.add(zone);
    }
  }
  if (enabled && !adLibrary) {
    adLibrary = true;
    const script = document.createElement('script'); script.async = true;
    script.src = 'https://poweredby.jads.co/js/jads.js'; script.dataset.cfasync = 'false';
    document.head.append(script);
  }
}
function image(url, fallback) {
  const element = document.createElement('img'); element.src = url; element.alt = ''; element.loading = 'lazy';
  element.addEventListener('error', () => element.replaceWith(fallback), { once: true });
  return element;
}
function render(data) {
  document.getElementById('hub-title').textContent = data.title;
  document.getElementById('hub-bio').textContent = data.bio;
  document.title = data.title + ' · All links';
  const fallback = document.createElement('span'); fallback.textContent = (data.title || 'V').slice(0, 1);
  document.getElementById('avatar').replaceChildren(data.image ? image(data.image, fallback) : fallback);
  const cards = [];
  for (const link of data.links) {
    let url; try { url = new URL(link.url); } catch { continue; }
    if (!['https:', 'http:'].includes(url.protocol)) continue;
    const card = document.createElement('a'); card.className = 'link-card'; card.href = url.href;
    card.target = '_blank'; card.rel = 'noopener noreferrer';
    const icon = document.createElement('span'); icon.className = 'card-icon';
    icon.textContent = url.hostname === 't.me' ? '✈' : '↗'; icon.setAttribute('aria-hidden', 'true');
    const picture = link.image ? image(link.image, icon) : icon;
    if (link.image) picture.className = 'card-image';
    const text = document.createElement('span'); text.className = 'card-text';
    const title = document.createElement('strong'); title.textContent = link.title; text.append(title);
    if (link.description) { const description = document.createElement('span'); description.textContent = link.description; text.append(description); }
    const host = document.createElement('small'); host.textContent = url.hostname; text.append(host);
    const arrow = document.createElement('span'); arrow.className = 'card-arrow'; arrow.textContent = '↗'; arrow.setAttribute('aria-hidden', 'true');
    card.append(picture, text, arrow); cards.push(card);
  }
  document.getElementById('hub-links').replaceChildren(...cards);
  document.getElementById('hub-status').textContent = cards.length ? '' : 'New links are coming soon.';
  banners(Boolean(data.ads_enabled));
}
async function refresh() {
  if (loading) return; loading = true;
  const retry = document.getElementById('retry'); retry.disabled = true;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 20000);
  try {
    const response = await fetch('/api/links/', { signal: controller.signal });
    if (!response.ok) throw new Error('Unavailable');
    const data = await response.json();
    if (!Array.isArray(data.links)) throw new Error('Invalid link data');
    render(data); retry.hidden = true;
  } catch {
    document.getElementById('hub-status').textContent = 'The latest links are taking a moment to load. Please refresh shortly.';
    retry.hidden = false;
  } finally { clearTimeout(timer); loading = false; retry.disabled = false; }
}
document.getElementById('retry').addEventListener('click', refresh);
void refresh(); setInterval(() => { if (!document.hidden) void refresh(); }, 60000);
