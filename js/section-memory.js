(function (root) {
  'use strict';

  // Lo que había abierto en cada sección al salir de ella: ruta, camino de
  // vuelta y altura de la página. Solo dura lo que dura la sesión.
  function create() {
    var saved = Object.create(null);
    return {
      save: function (section, route, history, scrollY) {
        saved[section] = { route: route, history: history.slice(), scrollY: scrollY };
      },
      // Se entrega una sola vez: al salir de la sección se vuelve a guardar.
      take: function (section) {
        var entry = saved[section] || null;
        delete saved[section];
        return entry;
      },
      clear: function () {
        saved = Object.create(null);
      }
    };
  }

  root.SonarisSectionMemory = { create: create };
  if (typeof module !== 'undefined' && module.exports) module.exports = root.SonarisSectionMemory;
})(typeof globalThis !== 'undefined' ? globalThis : this);
