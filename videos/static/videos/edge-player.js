const link = document.querySelector('#edge-play');
const player = document.querySelector('#edge-player');
const status = document.querySelector('#playback-status');
const share = document.querySelector('#watch-share');

if (share && navigator.clipboard) {
  share.hidden = false;
  share.addEventListener('click', async () => {
    const shareStatus = document.querySelector('#watch-share-status');
    try {
      await navigator.clipboard.writeText(location.origin + location.pathname);
      shareStatus.textContent = 'Link copied.';
    } catch {
      shareStatus.textContent = 'Copy the link from your address bar.';
    }
  });
}

player.addEventListener('waiting', () => {
  status.textContent = 'Loading video…';
});
player.addEventListener('playing', () => {
  link.hidden = true;
  link.disabled = false;
  status.textContent = '';
});
player.addEventListener('error', () => {
  link.hidden = false;
  link.disabled = false;
  status.textContent = 'Video could not load. Tap Retry video to request it again.';
  link.textContent = 'Retry video';
});
link.addEventListener('click', (event) => {
  event.preventDefault();
  event.stopImmediatePropagation();
  player.dispatchEvent(new CustomEvent('vt-play-click'));
  status.textContent = 'Loading video…';
  if (player.error) player.load();
  link.disabled = true;
  // Keep play() in the user's click event for mobile browser playback permission.
  try {
    Promise.resolve(player.play()).catch(() => {
      link.hidden = false;
      if (!player.error) status.textContent = 'Tap Play video or the player controls to start playback.';
    }).finally(() => { link.disabled = false; });
  } catch {
    link.disabled = false;
    status.textContent = 'Tap the player controls to start playback.';
  }
}, true);
// Native video controls must keep their own click behavior without activating page-level ads.
player.addEventListener('click', event => event.stopPropagation(), true);
