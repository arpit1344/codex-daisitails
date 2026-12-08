const engagement = document.querySelector('#video-engagement');
const reactions = [...engagement.querySelectorAll('button[data-reaction]')];
const endpoint = '/api/engagement/' + encodeURIComponent(engagement.dataset.slug) + '/';
const engagementStatus = document.querySelector('#engagement-status');
let busy = false;
let ready = false;
let viewed = false;
let started = false;

// Serialize analytics calls with reactions so the first request establishes one visitor cookie.
let activity = Promise.resolve();
function recordActivity(action) {
  activity = activity.then(() => fetch(endpoint + action + '/', { method: 'POST', keepalive: true })).catch(() => {});
}

async function syncEngagement(action = '') {
  if (busy) return;
  busy = true;
  reactions.forEach(button => { button.disabled = true; });
  try {
    const response = await fetch(endpoint + (action ? action + '/' : ''), {
      method: action ? 'POST' : 'GET',
    });
    if (!response.ok) throw new Error('Counts unavailable');
    const stats = await response.json();
    ready = true;
    if (action === 'view') viewed = true;
    document.querySelector('#view-count').textContent = stats.views.toLocaleString() + ' views';
    for (const button of reactions) {
      const value = Number(button.dataset.reaction);
      button.setAttribute('aria-pressed', String(value === stats.reaction));
      button.querySelector('span').textContent = (value === 1 ? stats.likes : stats.dislikes).toLocaleString();
    }
    engagementStatus.textContent = '';
  } catch {
    engagementStatus.textContent = 'Could not update counts. Try again shortly.';
    return;
  } finally {
    busy = false;
    reactions.forEach(button => { button.disabled = !ready; });
  }
  if (started && !viewed) void syncEngagement('view');
}

for (const button of reactions) {
  button.addEventListener('click', () => {
    const selected = button.getAttribute('aria-pressed') === 'true';
    const action = button.dataset.reaction === '1' ? 'like' : 'dislike';
    void syncEngagement(selected ? 'clear' : action);
  });
}

document.querySelector('#edge-player')?.addEventListener('playing', () => {
  started = true;
  if (ready && !viewed) void syncEngagement('view');
});
recordActivity('open');
document.querySelector('#edge-player')?.addEventListener('vt-play-click', () => recordActivity('click'));
void activity.then(() => syncEngagement());
setInterval(() => {
  if (!document.hidden) void syncEngagement();
}, 30000);
