(function (root) {
  'use strict';

  var UP_PX = 12;

  // Decide si la barra de secciones se esconde: al bajar sí; basta subir un
  // poco para recuperarla. Cerca del principio siempre está en su sitio.
  function createState() {
    var lastY = 0;
    var climbed = 0;
    var away = false;
    return function (y, past) {
      var delta = y - lastY;
      lastY = y;
      if (!past) {
        away = false;
        climbed = 0;
      } else if (delta > 0) {
        away = true;
        climbed = 0;
      } else if (delta < 0) {
        climbed -= delta;
        if (climbed >= UP_PX) away = false;
      }
      return away;
    };
  }

  function attach(view, nav) {
    var next = createState();
    root.addEventListener('scroll', function () {
      // El hueco propio de la barra ya ha salido por arriba de la ventana.
      var past = view.getBoundingClientRect().top < -(nav.offsetHeight + 120);
      var away = next(root.pageYOffset, past);
      nav.classList.toggle('is-stuck', past);
      nav.classList.toggle('is-away', away);
    }, { passive: true });
  }

  root.SonarisTabsReveal = { createState: createState, attach: attach };
  if (typeof module !== 'undefined' && module.exports) module.exports = root.SonarisTabsReveal;

  if (root.document) {
    var view = root.document.getElementById('library-view');
    var nav = view && view.querySelector('.tabs');
    if (nav) attach(view, nav);
  }
})(typeof globalThis !== 'undefined' ? globalThis : this);
