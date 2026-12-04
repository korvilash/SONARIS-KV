(function (root) {
  'use strict';

  var DAY_MS = 24 * 60 * 60 * 1000;

  function rejectedText(count) {
    return count + (count === 1 ? ' escucha rechazada' : ' escuchas rechazadas') +
      ' por el servidor. Se conservan y se reintentan al volver a conectar.';
  }

  var MONTHS = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];

  // Barras del periodo (en UTC), incluidos los huecos sin escuchas:
  // por días en semanas y meses, por meses en años y en todo el historial.
  function activity(summary, now) {
    var monthly = /year|all_time/.test(summary.period);
    var size = monthly ? 7 : 10;
    var totals = {};
    summary.daily.forEach(function (day) {
      var key = day.date.slice(0, size);
      totals[key] = (totals[key] || 0) + day.listen_count;
    });
    var end = now.getTime();
    if (summary.to) end = Math.min(end, Date.parse(summary.to) - 1);
    var first = summary.from || (summary.daily[0] && summary.daily[0].date);
    if (!first) return [];
    var cursor = new Date(Date.parse(first));
    if (monthly) cursor.setUTCDate(1);
    var buckets = [];
    while (cursor.getTime() <= end) {
      var key = cursor.toISOString().slice(0, size);
      buckets.push({
        key: key,
        label: monthly ? MONTHS[cursor.getUTCMonth()] : key.slice(8) + '/' + key.slice(5, 7),
        count: totals[key] || 0
      });
      if (monthly) cursor.setUTCMonth(cursor.getUTCMonth() + 1);
      else cursor.setUTCDate(cursor.getUTCDate() + 1);
    }
    // En historiales largos se muestran los dos últimos años.
    return buckets.slice(monthly ? -24 : -31);
  }

  var LOCKED_YEAR = 2027;

  function create(options) {
    var items = options.items;
    var title = options.title;
    var clearItems = options.clearItems;
    var setMessage = options.setMessage;
    var navigation = options.navigation;
    var SonarisListen = root.SonarisListen;
    var listenPeriod = 'this_month';
    var listenRequestGeneration = 0;
    var wrappedYear = new Date().getFullYear();
    var wrappedRequestGeneration = 0;
    var unsavedAccount = null;

    function loaderMessage(text) { setMessage(text); }

    function listenNode(tag, className, value) {
      var element = document.createElement(tag);
      element.className = className || '';
      if (value !== undefined) element.textContent = value;
      return element;
    }

    function listenSettings(status) {
      var section = listenNode('section', 'listen-settings');
      var panel = listenNode('details', 'listen-connection');
      panel.open = !SonarisListen.isConfigured() || Boolean(unsavedAccount) ||
        Boolean(status && (status.error || status.rejected));
      panel.appendChild(listenNode('summary', '', SonarisListen.isConfigured()
        ? 'Conexión con Sonaris Listen' : 'Conectar con Sonaris Listen'));
      section.appendChild(panel);
      var description = listenNode('p', 'listen-description',
        'En tu servidor ejecuta «sonaris-listen pair» y escribe aquí la dirección y el código que muestra. La contraseña de Navidrome no se envía a este servicio.');
      panel.appendChild(description);
      var connected = listenNode('p', 'listen-connected',
        'Conectado a ' + SonarisListen.getEndpoint());
      connected.hidden = !SonarisListen.isConfigured();
      panel.appendChild(connected);
      var form = listenNode('form', 'listen-config-form');
      var endpointLabel = listenNode('label', '', 'Dirección del servidor');
      var endpoint = listenNode('input', '');
      // No es type="url": se admite escribir solo la IP.
      endpoint.type = 'text';
      endpoint.required = true;
      endpoint.placeholder = '192.168.1.25';
      endpoint.autocomplete = 'url';
      endpoint.spellcheck = false;
      endpoint.value = SonarisListen.getEndpoint();
      endpointLabel.appendChild(endpoint);
      form.appendChild(endpointLabel);
      var codeLabel = listenNode('label', '', 'Código de conexión o invitación');
      var code = listenNode('input', '');
      code.type = 'text';
      code.placeholder = '1234-5678';
      code.autocomplete = 'off';
      code.spellcheck = false;
      codeLabel.appendChild(code);
      form.appendChild(codeLabel);
      var tokenLabel = listenNode('label', '', 'Token de Sonaris Listen');
      var token = listenNode('input', '');
      token.type = 'password';
      token.autocomplete = 'off';
      tokenLabel.appendChild(token);
      tokenLabel.hidden = true;
      form.appendChild(tokenLabel);
      var rememberLabel = listenNode('label', 'listen-remember-token');
      var remember = listenNode('input', '');
      remember.type = 'checkbox';
      rememberLabel.appendChild(remember);
      rememberLabel.appendChild(document.createTextNode('Recordar este dispositivo (guarda el token sin cifrar)'));
      form.appendChild(rememberLabel);
      var submit = listenNode('button', 'primary-button', 'Conectar');
      submit.type = 'submit';
      form.appendChild(submit);
      var tokenToggle = listenNode('button', 'secondary-button', 'Usar un token');
      tokenToggle.type = 'button';
      form.appendChild(tokenToggle);
      var error = listenNode('p', 'listen-config-error');
      error.setAttribute('role', 'status');
      form.appendChild(error);
      var forgetButton = listenNode('button', 'secondary-button', 'Desconectar y olvidar el token');
      forgetButton.type = 'button';
      forgetButton.hidden = !SonarisListen.isConfigured();
      form.appendChild(forgetButton);
      panel.appendChild(form);
      function showToken(visible) {
        tokenLabel.hidden = !visible;
        codeLabel.hidden = visible;
        tokenToggle.textContent = visible ? 'Usar un código' : 'Usar un token';
      }
      tokenToggle.addEventListener('click', function () { showToken(tokenLabel.hidden); });
      if (unsavedAccount) {
        showToken(true);
        token.value = unsavedAccount.token;
        token.type = 'text';
        error.textContent = 'Cuenta creada (' + unsavedAccount.userId +
          '). Copia y guarda el token ahora; no se puede recuperar.';
      }
      var pending = status && status.pending ? status.pending : 0;
      panel.appendChild(listenNode('p', 'listen-pending',
        pending + (pending === 1 ? ' escucha pendiente de sincronización.' :
          ' escuchas pendientes de sincronización.')));
      var syncError = listenNode('p', 'listen-sync-error', status && status.error || '');
      syncError.setAttribute('role', 'status');
      syncError.hidden = !(status && status.error);
      panel.appendChild(syncError);
      var rejected = status && status.rejected ? status.rejected : 0;
      var rejectedNote = listenNode('p', 'listen-rejected', rejectedText(rejected));
      rejectedNote.hidden = !rejected;
      panel.appendChild(rejectedNote);
      forgetButton.addEventListener('click', function () {
        if (SonarisListen.forget()) {
          error.textContent = 'No se pudo borrar el token guardado en este dispositivo.';
          return;
        }
        unsavedAccount = null;
        loadListen(navigation());
      });
      function showConnected(result) {
        connected.textContent = 'Conectado a ' + SonarisListen.getEndpoint();
        connected.hidden = false;
        endpoint.value = SonarisListen.getEndpoint();
        forgetButton.hidden = false;
        submit.disabled = false;
        if (result.error) {
          error.textContent = 'Conectado; quedan escuchas pendientes: ' + result.pending +
            '. ' + result.error;
        }
        refreshData(section);
      }

      function connectWithToken() {
        SonarisListen.configure(endpoint.value, token.value, remember.checked).then(function (result) {
          unsavedAccount = null;
          token.value = '';
          token.type = 'password';
          error.textContent = 'Conexión verificada. Las escuchas pendientes se sincronizarán automáticamente.';
          showConnected(result);
        }).catch(function (configurationError) {
          error.textContent = configurationError.message;
          submit.disabled = false;
        });
      }

      // Una invitación crea una cuenta cuyo token solo se puede recuperar aquí;
      // con un código de emparejamiento basta pedir otro.
      function keepToken(account) {
        showToken(true);
        token.value = account.token;
        token.type = 'text';
        unsavedAccount = account;
      }

      function connectWithCode() {
        SonarisListen.register(endpoint.value, code.value, remember.checked).then(function (result) {
          unsavedAccount = null;
          code.value = '';
          if (result.kind === 'pair') {
            error.textContent = remember.checked
              ? 'Dispositivo conectado y recordado.'
              : 'Dispositivo conectado hasta cerrar la aplicación.';
          } else if (remember.checked) {
            error.textContent = 'Cuenta creada (' + result.userId + ') y token guardado en este dispositivo.';
          } else {
            keepToken({ token: result.token, userId: result.userId });
            error.textContent = 'Cuenta creada (' + result.userId +
              '). Copia y guarda el token ahora; no se puede recuperar.';
          }
          showConnected(result.status);
        }).catch(function (registrationError) {
          error.textContent = registrationError.message;
          if (registrationError.registrationToken && registrationError.registrationKind !== 'pair') {
            keepToken({
              token: registrationError.registrationToken,
              userId: registrationError.registrationUserId
            });
            error.textContent += ' La cuenta se creó (' + registrationError.registrationUserId +
              '); guarda este token ahora.';
          }
          submit.disabled = false;
        });
      }

      form.addEventListener('submit', function (event) {
        event.preventDefault();
        submit.disabled = true;
        error.textContent = '';
        if (tokenLabel.hidden) connectWithCode();
        else connectWithToken();
      });
      items.appendChild(section);
      return section;
    }

    function listenPeriodTabs(selectedPeriod, onChange) {
      var tabs = listenNode('div', 'listen-periods');
      [
        ['this_week', 'Semana'],
        ['this_month', 'Mes'],
        ['this_year', 'Año'],
        ['all_time', 'Todo'],
        ['last_week', 'Semana pasada'],
        ['last_month', 'Mes pasado'],
        ['last_year', 'Año pasado']
      ].forEach(function (value) {
        var active = value[0] === selectedPeriod;
        var button = listenNode('button', 'listen-period' + (active ? ' is-active' : ''), value[1]);
        button.type = 'button';
        button.setAttribute('aria-pressed', String(active));
        button.addEventListener('click', function () { onChange(value[0]); });
        tabs.appendChild(button);
      });
      return tabs;
    }

    function listenRanking(titleText, values, kind) {
      var section = listenNode('section', 'listen-data-card');
      section.appendChild(listenNode('h2', '', titleText));
      var list = listenNode('ol', 'listen-ranking');
      var top = values.reduce(function (max, item) { return Math.max(max, item.listen_count); }, 1);
      values.forEach(function (item) {
        var label = kind === 'tracks' ? item.title + ' · ' + item.artist :
          kind === 'albums' ? item.name + ' · ' + item.artist : item.name;
        var row = listenNode('li', '');
        row.appendChild(listenNode('span', 'listen-ranking-name', label));
        row.appendChild(listenNode('span', 'listen-ranking-count', item.listen_count + (item.listen_count === 1 ? ' escucha' : ' escuchas')));
        // Barra proporcional al más escuchado.
        row.style.backgroundSize = Math.round(item.listen_count / top * 100) + '% 100%';
        list.appendChild(row);
      });
      if (!values.length) list.appendChild(listenNode('li', 'listen-empty', 'Sin datos en este periodo.'));
      section.appendChild(list);
      return section;
    }

    function listenHistoryRow(listen) {
      var row = listenNode('li', 'listen-history-row');
      var copy = listenNode('div', 'listen-history-copy');
      copy.appendChild(listenNode('strong', '', listen.title));
      copy.appendChild(listenNode('span', '',
        listen.artist + (listen.album ? ' · ' + listen.album : '')));
      var time = listenNode('time', 'listen-history-time');
      time.dateTime = listen.started_at;
      time.textContent = new Date(listen.started_at).toLocaleString();
      row.appendChild(copy);
      row.appendChild(time);
      return row;
    }

    function clearData(settings) {
      while (items.firstChild && items.firstChild !== settings) items.removeChild(items.firstChild);
    }

    function renderListenData(generation, result, settings) {
      if (generation !== navigation()) return;
      var summary = result[0];
      clearData(settings);
      function add(node) { items.insertBefore(node, settings); }
      var toolbar = listenNode('section', 'listen-toolbar');
      toolbar.appendChild(listenNode('h2', '', 'Estadísticas'));
      toolbar.appendChild(listenPeriodTabs(listenPeriod, function (period) {
        listenPeriod = period;
        refreshData(settings);
      }));
      add(toolbar);

      var summaryGrid = listenNode('section', 'listen-summary-grid');
      [
        ['Escuchas', summary.listen_count],
        ['Tiempo escuchado', formatListenTime(summary.listened_seconds)],
        ['Canciones distintas', summary.unique_tracks]
      ].forEach(function (stat) {
        var card = listenNode('div', 'listen-stat-card');
        card.appendChild(listenNode('span', 'listen-stat-label', stat[0]));
        card.appendChild(listenNode('strong', 'listen-stat-value', String(stat[1])));
        summaryGrid.appendChild(card);
      });
      add(summaryGrid);

      var rankings = listenNode('div', 'listen-rankings');
      rankings.appendChild(listenRanking('Artistas más escuchados', result[1].items, 'artists'));
      rankings.appendChild(listenRanking('Álbumes más escuchados', result[2].items, 'albums'));
      rankings.appendChild(listenRanking('Canciones más escuchadas', result[3].items, 'tracks'));
      add(rankings);

      var recent = listenNode('section', 'listen-data-card listen-history');
      recent.appendChild(listenNode('h2', '', 'Historial reciente'));
      var history = listenNode('ol', 'listen-history-list');
      result[4].forEach(function (listen) { history.appendChild(listenHistoryRow(listen)); });
      if (!result[4].length) history.appendChild(listenNode('li', 'listen-empty', 'No hay escuchas registradas todavía.'));
      recent.appendChild(history);
      var period = listenPeriod;
      var nextCursor = result[4].length === 50 ? result[4][result[4].length - 1].id : null;
      if (nextCursor) {
        var more = listenNode('button', 'secondary-button listen-more', 'Cargar más historial');
        more.type = 'button';
        more.addEventListener('click', function () {
          more.disabled = true;
          SonarisListen.getHistory(period, null, 50, nextCursor).then(function (page) {
            page.forEach(function (listen) { history.appendChild(listenHistoryRow(listen)); });
            nextCursor = page.length === 50 ? page[page.length - 1].id : null;
            if (!nextCursor) more.hidden = true;
          }).catch(function (error) {
            setMessage('No se pudo cargar más historial: ' + error.message);
          }).then(function () { more.disabled = false; });
        });
        recent.appendChild(more);
      }
      add(recent);

      var activityCard = listenNode('section', 'listen-data-card listen-activity');
      activityCard.appendChild(listenNode('h2', '', /year|all_time/.test(summary.period)
        ? 'Escuchas por mes' : 'Escuchas por día'));
      var buckets = activity(summary, new Date());
      var maxCount = buckets.reduce(function (maximum, bucket) {
        return Math.max(maximum, bucket.count);
      }, 1);
      var chart = listenNode('ol', 'listen-chart');
      buckets.forEach(function (bucket) {
        var column = listenNode('li', 'listen-chart-day');
        var bar = listenNode('span', 'listen-chart-bar');
        bar.style.height = Math.max(2, bucket.count / maxCount * 80) + '%';
        bar.title = bucket.label + ': ' + bucket.count + ' escuchas';
        bar.setAttribute('role', 'img');
        bar.setAttribute('aria-label', bucket.key + ': ' + bucket.count + ' escuchas');
        column.appendChild(bar);
        column.appendChild(listenNode('span', 'listen-chart-date', bucket.label));
        chart.appendChild(column);
      });
      if (!summary.daily.length) activityCard.appendChild(listenNode('p', 'listen-empty', 'Aún no hay actividad.'));
      else activityCard.appendChild(chart);
      // La gráfica va antes de las clasificaciones, como resumen del periodo.
      items.insertBefore(activityCard, rankings);
    }

    function formatListenTime(seconds) {
      seconds = Math.max(0, Math.floor(Number(seconds) || 0));
      var minutes = Math.floor(seconds / 60);
      var hours = Math.floor(minutes / 60);
      if (hours) return hours + ' h ' + (minutes % 60) + ' min';
      if (seconds > 0 && minutes === 0) return '<1 min';
      return minutes + ' min';
    }

    function loadListen(generation) {
      title.textContent = 'Sonaris Listen';
      items.classList.add('is-listen');
      clearItems();
      setMessage('');
      var settings = listenSettings(SonarisListen.getStatus());
      return refreshData(settings, generation);
    }

    function refreshData(settings, generation) {
      // Si el usuario ya cambió de vista, no se pinta nada encima de la otra.
      if (settings.parentNode !== items) return Promise.resolve();
      if (generation === undefined) generation = navigation();
      var requestGeneration = ++listenRequestGeneration;
      function isStale() {
        return generation !== navigation() || requestGeneration !== listenRequestGeneration ||
          settings.parentNode !== items;
      }
      if (!SonarisListen.isConfigured()) {
        clearData(settings);
        setMessage('Conecta tu API propia para consultar estadísticas y sincronizar las escuchas pendientes.');
        return Promise.resolve();
      }
      setMessage('');
      return Promise.all([
        SonarisListen.getStats(listenPeriod),
        SonarisListen.getTop('artists', listenPeriod, 10),
        SonarisListen.getTop('albums', listenPeriod, 10),
        SonarisListen.getTop('tracks', listenPeriod, 10),
        SonarisListen.getHistory(listenPeriod, null, 50)
      ]).then(function (result) {
        if (isStale()) return;
        renderListenData(generation, result, settings);
      }).catch(function (error) {
        if (isStale()) return;
        clearData(settings);
        setMessage('No se pudieron cargar las estadísticas de Listen: ' + error.message);
      });
    }

    function isCurrent(generation, requestGeneration) {
      return generation === navigation() && requestGeneration === wrappedRequestGeneration;
    }

    // Pantalla de espera: portadas al azar del servidor en movimiento.
    function showLocked(generation, requestGeneration, state, note) {
      clearItems();
      title.textContent = 'Wrapped';
      setMessage('');
      var screen = listenNode('section', 'wrapped-locked');
      var wall = listenNode('div', 'wrapped-wall');
      wall.setAttribute('aria-hidden', 'true');
      screen.appendChild(wall);
      var copy = listenNode('div', 'wrapped-locked-copy');
      copy.appendChild(listenNode('h2', '', 'Wrapped ' + LOCKED_YEAR + ' en camino'));
      copy.appendChild(listenNode('p', 'wrapped-locked-tagline', 'Lo bueno se hace esperar.'));
      if (note) copy.appendChild(listenNode('p', 'wrapped-locked-note', note));
      if (state && state.admin) copy.appendChild(lockButton(true, 'Desbloquear Wrapped para todos'));
      screen.appendChild(copy);
      items.appendChild(screen);
      if (options.covers) {
        options.covers().then(function (covers) {
          if (!isCurrent(generation, requestGeneration)) return;
          covers.forEach(function (cover, index) {
            cover.style.animationDelay = (index % 7) * -1.3 + 's';
            wall.appendChild(cover);
          });
        }).catch(function () { /* Sin portadas la pantalla sigue valiendo. */ });
      }
      // Quien esté esperando ve el desbloqueo sin salir de la sección.
      if (state && !state.admin && root.setTimeout) {
        var timer = root.setTimeout(function () {
          if (!isCurrent(generation, requestGeneration)) return;
          SonarisListen.getWrappedState().then(function (next) {
            if (!isCurrent(generation, requestGeneration)) return;
            loadWrapped(generation, next.unlocked ? undefined : next);
          }).catch(function () { loadWrapped(generation); });
        }, 30000);
        if (timer && timer.unref) timer.unref();
      }
    }

    function lockButton(unlock, label) {
      var button = listenNode('button', unlock ? 'primary-button' : 'secondary-button', label);
      button.type = 'button';
      button.addEventListener('click', function () {
        button.disabled = true;
        SonarisListen.setWrappedUnlocked(unlock).then(function () {
          return loadWrapped(navigation());
        }).catch(function (error) {
          button.disabled = false;
          setMessage('No se pudo cambiar el Wrapped: ' + error.message);
        });
      });
      return button;
    }

    function loadWrapped(generation, knownState) {
      var requestGeneration = ++wrappedRequestGeneration;
      items.classList.add('is-listen');
      if (!SonarisListen.isConfigured()) {
        showLocked(generation, requestGeneration, null,
          'Conecta Sonaris Listen en la sección Listen para que tus escuchas cuenten.');
        return Promise.resolve();
      }
      var stateRequest = knownState ? Promise.resolve(knownState) : SonarisListen.getWrappedState();
      return stateRequest.then(function (state) {
        if (!isCurrent(generation, requestGeneration)) return;
        if (!state.unlocked) return showLocked(generation, requestGeneration, state);
        return showWrapped(generation, requestGeneration, state);
      }, function (error) {
        if (!isCurrent(generation, requestGeneration)) return;
        showLocked(generation, requestGeneration, null, error.status === 404
          ? 'Actualiza Sonaris Listen en el servidor con «sonaris-listen update».'
          : error.message);
      });
    }

    function showWrapped(generation, requestGeneration, state) {
      title.textContent = 'Wrapped ' + wrappedYear;
      clearItems();
      loaderMessage('Calculando tu Wrapped con el historial guardado…');
      return Promise.all([
        SonarisListen.getWrapped(wrappedYear),
        wrappedYear > 2000 ? SonarisListen.getWrapped(wrappedYear - 1) : Promise.resolve(null)
      ]).then(function (results) {
        if (!isCurrent(generation, requestGeneration)) return;
        var wrapped = results[0];
        var previous = results[1];
        var hero = document.createElement('section');
        hero.className = 'wrapped-hero';
        var copy = document.createElement('div');
        copy.className = 'wrapped-copy';
        var eyebrow = document.createElement('p');
        eyebrow.className = 'wrapped-eyebrow';
        eyebrow.textContent = 'SONARIS LISTEN · TU AÑO EN MÚSICA';
        var year = document.createElement('p');
        year.className = 'wrapped-year';
        year.textContent = String(wrapped.year);
        var title = document.createElement('h2');
        title.className = 'wrapped-title';
        title.textContent = 'WRAPPED';
        var total = document.createElement('p');
        total.className = 'wrapped-total';
        total.textContent = wrapped.listen_count + ' escuchas · ' +
          formatListenTime(wrapped.listened_seconds) + ' escuchados';
        var comparison = document.createElement('p');
        comparison.className = 'wrapped-comparison';
        var currentArtist = wrapped.top_artists[0] && wrapped.top_artists[0].name;
        var previousArtist = previous && previous.top_artists[0] && previous.top_artists[0].name;
        comparison.textContent = previous ?
          'Año anterior: ' + previous.listen_count + ' escuchas · ' +
            formatListenTime(previous.listened_seconds) +
            (currentArtist || previousArtist ? ' · Artista principal: ' +
              (currentArtist || '—') + ' (antes: ' + (previousArtist || '—') + ')' : '') :
          'Aún no hay un año anterior para comparar.';
        copy.appendChild(eyebrow);
        copy.appendChild(year);
        copy.appendChild(title);
        copy.appendChild(total);
        copy.appendChild(comparison);
        hero.appendChild(copy);
        items.appendChild(hero);
        var period = listenNode('section', 'wrapped-year-picker');
        var previousYear = listenNode('button', 'secondary-button', 'Año anterior');
        previousYear.type = 'button';
        previousYear.disabled = wrappedYear <= 2000;
        previousYear.addEventListener('click', function () {
          wrappedYear -= 1;
          loadWrapped(navigation());
        });
        var nextYear = listenNode('button', 'secondary-button', 'Año siguiente');
        nextYear.type = 'button';
        nextYear.disabled = wrappedYear >= new Date().getFullYear();
        nextYear.addEventListener('click', function () {
          wrappedYear += 1;
          loadWrapped(navigation());
        });
        period.appendChild(previousYear);
        period.appendChild(nextYear);
        if (state.admin) period.appendChild(lockButton(false, 'Volver a bloquear para todos'));
        items.appendChild(period);
        var highlights = listenNode('div', 'listen-rankings wrapped-rankings');
        highlights.appendChild(listenRanking('Canciones favoritas', wrapped.top_tracks, 'tracks'));
        highlights.appendChild(listenRanking('Artistas favoritos', wrapped.top_artists, 'artists'));
        highlights.appendChild(listenRanking('Álbumes más reproducidos', wrapped.top_albums, 'albums'));
        items.appendChild(highlights);
        var monthly = listenNode('section', 'listen-data-card listen-activity');
        monthly.appendChild(listenNode('h2', '', 'Evolución mensual'));
        var chart = listenNode('ol', 'listen-chart');
        var maximum = wrapped.monthly.reduce(function (max, month) {
          return Math.max(max, month.listen_count);
        }, 1);
        wrapped.monthly.forEach(function (month) {
          var column = listenNode('li', 'listen-chart-day');
          var bar = listenNode('span', 'listen-chart-bar');
          bar.style.height = Math.max(4, month.listen_count / maximum * 100) + '%';
          bar.title = month.listen_count + ' escuchas';
          bar.setAttribute('role', 'img');
          bar.setAttribute('aria-label', month.month + ': ' + month.listen_count + ' escuchas');
          column.appendChild(bar);
          column.appendChild(listenNode('span', 'listen-chart-date', ('0' + month.month).slice(-2)));
          chart.appendChild(column);
        });
        if (!wrapped.monthly.length) monthly.appendChild(listenNode('p', 'listen-empty', 'Sin escuchas en este año.'));
        else monthly.appendChild(chart);
        items.appendChild(monthly);
        setMessage('');
      }).catch(function (error) {
        if (generation !== navigation() || requestGeneration !== wrappedRequestGeneration) return;
        setMessage('No se pudo generar el Wrapped: ' + error.message);
      });
    }

    SonarisListen.onStatus(function (listenStatus) {
      var pending = document.querySelector('.listen-pending');
      var syncError = document.querySelector('.listen-sync-error');
      var rejected = document.querySelector('.listen-rejected');
      if (pending) {
        pending.textContent = listenStatus.pending +
          (listenStatus.pending === 1 ? ' escucha pendiente de sincronización.' :
            ' escuchas pendientes de sincronización.');
      }
      if (syncError) {
        syncError.textContent = listenStatus.error || '';
        syncError.hidden = !listenStatus.error;
      }
      if (rejected) {
        rejected.textContent = rejectedText(listenStatus.rejected);
        rejected.hidden = !listenStatus.rejected;
      }
    });

    return {
      loadListen: loadListen,
      loadWrapped: loadWrapped,
      // Al cambiar de cuenta de Navidrome no debe quedar un token a la vista.
      reset: function () { unsavedAccount = null; }
    };
  }

  root.SonarisListenView = { create: create, activity: activity };
  if (typeof module !== 'undefined' && module.exports) module.exports = root.SonarisListenView;
})(typeof globalThis !== 'undefined' ? globalThis : this);
