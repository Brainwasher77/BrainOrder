// En iPhone la app instalada no comparte datos con Safari: sin «start_url», el ícono abre la misma dirección que
// estás viendo (con tu código), y no hay que vincular dos veces.
if (/iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1))
  document.querySelector('link[rel=manifest]').href = 'manifest-ios.webmanifest';
