const banner = document.querySelector('#site-ad-banner');
const wideBanner = matchMedia('(min-width: 520px)');

function setBanner() {
  const wide = wideBanner.matches;
  banner.width = wide ? 468 : 320;
  banner.height = wide ? 60 : 50;
  banner.src = wide ? banner.dataset.wide : banner.dataset.narrow;
}

setBanner();
wideBanner.addEventListener('change', setBanner);

const tallBanner = document.querySelector('#site-ad-tall');
if (tallBanner) {
  const desktop = matchMedia('(min-width: 900px)');
  const setTallBanner = () => {
    tallBanner.hidden = !desktop.matches;
    if (desktop.matches) tallBanner.src = tallBanner.dataset.src;
    else tallBanner.removeAttribute('src');
  };
  setTallBanner();
  desktop.addEventListener('change', setTallBanner);
}
