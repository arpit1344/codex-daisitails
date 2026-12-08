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
  status.textContent = '';
});
player.addEventListener('error', () => {
  link.hidden = false;
  status.textContent = 'Playback is unavailable. You can try the original video page.';
  link.textContent = 'Open original video page';
});
link.addEventListener('click', (event) => {
  if (player.error) return;
  event.preventDefault();
  status.textContent = 'Loading video…';
  player.play().catch(() => {
    if (!player.error) status.textContent = 'Tap the player to start playback.';
  });
});
