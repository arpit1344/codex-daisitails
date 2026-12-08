const params = new URLSearchParams(location.search);
const search = document.querySelector('.header-search');
const filters = document.querySelector('#categories');
const results = document.querySelector('#edge-results');
const popular = document.querySelector('#popular-results');
const popularSection = document.querySelector('#popular-section');
const catalogHeading = document.querySelector('#catalog-heading');
const cards = [...results.children];
const baseline = new Map(cards.map(card => [card, Number(card.dataset.views)]));

search.elements.q.value = params.get('q') ?? '';
for (const field of filters.querySelectorAll('select')) {
  if (params.has(field.name)) field.value = params.get(field.name);
}

function applyFilters() {
  const query = search.elements.q.value.trim().toLowerCase();
  const { category, language, duration, sort } = filters.elements;
  const sortField = { featured: 'featured', top: 'rating', views: 'views' }[sort.value];
  const mixed = !query && !category.value && !language.value && !duration.value && !params.has('sort');
  if (mixed) {
    const top = [...cards].sort((a, b) => Number(b.dataset.views) - Number(a.dataset.views))
      .slice(0, Math.min(3, Math.max(0, cards.length - 1)));
    const recent = cards.filter(card => !top.includes(card));
    for (const card of cards) card.hidden = false;
    placeCards(popular, top);
    placeCards(results, recent);
    popularSection.hidden = top.length === 0;
    catalogHeading.textContent = 'Recent uploads';
    document.querySelector('#empty').hidden = cards.length > 0;
    return;
  }
  popularSection.hidden = true;
  catalogHeading.textContent = sort.value === 'views' ? 'Most viewed' : 'Videos';
  const sorted = sortField
    ? [...cards].sort((a, b) => Number(b.dataset[sortField]) - Number(a.dataset[sortField]))
    : cards;

  let matches = 0;
  for (const card of sorted) {
    const data = card.dataset;
    const seconds = Number(data.duration);
    const durationMatch = {
      short: seconds > 0 && seconds < 300,
      medium: seconds >= 300 && seconds <= 1200,
      long: seconds > 1200,
    };
    card.hidden = !(data.search.toLowerCase().includes(query) &&
      (!category.value || category.value === data.category) &&
      (!language.value || language.value === data.language) &&
      (!duration.value || durationMatch[duration.value]));
    if (!card.hidden) matches += 1;
  }
  placeCards(results, sorted);
  document.querySelector('#empty').hidden = matches > 0;
}

function placeCards(container, ordered) {
  ordered.forEach((card, index) => {
    const current = container.children[index];
    if (current !== card) container.insertBefore(card, current ?? null);
  });
}

for (const form of [search, filters]) {
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const selected = new URLSearchParams(new FormData(filters));
    if (search.elements.q.value) selected.set('q', search.elements.q.value);
    history.replaceState(null, '', '?' + selected);
    params.set('sort', selected.get('sort'));
    applyFilters();
  });
}
applyFilters();

async function refreshUploads() {
  try {
    const response = await fetch('/api/uploads/');
    if (!response.ok) return;
    const fragment = document.createElement('template');
    fragment.innerHTML = await response.text();
    const incoming = [...fragment.content.querySelectorAll('article.card[data-slug]')];
    const slugs = new Set(incoming.map(card => card.dataset.slug));
    for (const old of [...cards]) {
      if (old.dataset.slug.startsWith('telegram-') && !slugs.has(old.dataset.slug)) {
        old.remove();
        cards.splice(cards.indexOf(old), 1);
        baseline.delete(old);
      }
    }
    for (const card of incoming.reverse()) {
      if (!/^telegram-[a-f0-9]{32}$/.test(card.dataset.slug)) continue;
      const old = cards.find(item => item.dataset.slug === card.dataset.slug);
      if (old) {
        old.replaceWith(card);
        cards.splice(cards.indexOf(old), 1);
        baseline.delete(old);
      }
      results.prepend(card);
      cards.unshift(card);
      baseline.set(card, Number(card.dataset.views));
    }
    applyFilters();
    void refreshViews();
  } catch {
    // Existing static videos remain available if the upload backend is waking up.
  }
}
void refreshUploads();
setInterval(() => { if (!document.hidden) void refreshUploads(); }, 60000);

async function refreshViews() {
  try {
    const response = await fetch('/api/engagement/');
    if (!response.ok) return;
    const counts = await response.json();
    for (const card of cards) {
      const views = baseline.get(card) + (counts[card.dataset.slug] || 0);
      card.dataset.views = views;
      card.querySelector('.card-views').textContent = views.toLocaleString() + ' views';
    }
    applyFilters();
  } catch {
    // Keep the last known counts while offline.
  }
}
void refreshViews();
setInterval(() => {
  if (!document.hidden) void refreshViews();
}, 30000);
