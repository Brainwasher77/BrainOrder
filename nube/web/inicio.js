// En iPhone la app instalada no comparte datos con Safari: sin «start_url», el ícono abre la misma dirección que
// estás viendo (con tu código), y no hay que vincular dos veces.
if (/iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1))
  document.querySelector('link[rel=manifest]').href = 'manifest-ios.webmanifest';

// Instalada en iPhone, iOS dice que la pantalla mide menos de lo que mide (le resta la barra de la hora) y la app
// quedaba cortada abajo: se usa el alto real del aparato.
if (navigator.standalone === true) {
  const fit = () => document.documentElement.style.setProperty('--h', innerWidth < innerHeight ? Math.max(innerHeight, screen.height, screen.width) + 'px' : '100%');
  fit(); addEventListener('resize', fit); addEventListener('pageshow', fit);
}
