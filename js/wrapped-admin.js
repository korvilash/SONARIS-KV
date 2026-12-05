// Controles del administrador: abrir, cerrar el recuento y crear cada Wrapped.
(function (root) {
  'use strict';

  function day(value) {
    return new Date(value).toLocaleDateString('es-ES', { day: 'numeric', month: 'long', year: 'numeric' });
  }

  function period(edition) {
    return 'Cuenta desde el ' + day(edition.from) +
      (edition.to ? ' hasta el ' + day(edition.to) + '.' : '. El recuento sigue abierto.');
  }

  // Botones disponibles para la edición que se está viendo. `confirm` pide pulsar dos veces.
  function actions(editions, edition) {
    var latest = editions[editions.length - 1];
    var list = [{
      label: edition.unlocked ? 'Volver a bloquear para todos' : 'Desbloquear Wrapped para todos',
      payload: { year: edition.year, unlocked: !edition.unlocked }
    }];
    if (edition.year !== latest.year) return list;
    list.push(latest.to
      ? { label: 'Reabrir el recuento de ' + latest.year, payload: { action: 'reopen', year: latest.year } }
      : { label: 'Cerrar el recuento de ' + latest.year, confirm: true,
        payload: { action: 'close', year: latest.year } });
    list.push({ label: 'Crear Wrapped ' + (latest.year + 1), confirm: true,
      payload: { action: 'create', year: latest.year + 1 } });
    if (editions.length > 1) {
      list.push({ label: 'Deshacer Wrapped ' + latest.year, confirm: true,
        payload: { action: 'delete', year: latest.year } });
    }
    return list;
  }

  // node(tag, className, text) crea elementos; run(payload) devuelve una promesa.
  function panel(editions, edition, node, run) {
    var box = node('section', 'wrapped-admin');
    box.appendChild(node('h3', '', 'Administrar Wrapped ' + edition.year));
    box.appendChild(node('p', 'wrapped-admin-period', period(edition)));
    var buttons = node('div', 'wrapped-admin-actions');
    actions(editions, edition).forEach(function (action) {
      var button = node('button', 'secondary-button', action.label);
      var armed = false;
      button.type = 'button';
      button.addEventListener('click', function () {
        if (action.confirm && !armed) {
          armed = true;
          button.textContent = 'Pulsa otra vez: ' + action.label;
          return;
        }
        button.disabled = true;
        run(action.payload).catch(function () {
          button.disabled = false;
          armed = false;
          button.textContent = action.label;
        });
      });
      button.addEventListener('blur', function () {
        armed = false;
        button.textContent = action.label;
      });
      buttons.appendChild(button);
    });
    box.appendChild(buttons);
    return box;
  }

  root.SonarisWrappedAdmin = { actions: actions, period: period, panel: panel };
  if (typeof module !== 'undefined' && module.exports) module.exports = root.SonarisWrappedAdmin;
})(typeof globalThis !== 'undefined' ? globalThis : this);
