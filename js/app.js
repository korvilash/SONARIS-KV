(function () {
  'use strict';

  var connectForm = document.getElementById('connect-form');
  var connectView = document.getElementById('connect-view');
  var libraryView = document.getElementById('library-view');
  var status = document.getElementById('connection-status');
  var message = document.getElementById('library-message');
  var items = document.getElementById('library-items');
  var title = document.getElementById('library-title');
  var backButton = document.getElementById('back-button');
  var api = null;
  var activeSection = 'albums';
  var returnToSection = 'albums';

  function setStatus(text) { status.textContent = text; }
  function setMessage(text) { message.textContent = text || ''; }
  function clearItems() { items.textContent = ''; }

  function textButton(label, detail, action) {
    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'library-card';
    var name = document.createElement('span');
    name.className = 'card-title';
    name.textContent = label || 'Sin título';
    button.appendChild(name);
    if (detail) {
      var subtitle = document.createElement('span');
      subtitle.className = 'card-subtitle';
      subtitle.textContent = detail;
      button.appendChild(subtitle);
    }
    button.addEventListener('click', action);
    items.appendChild(button);
  }

  function albumCard(album) {
    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'library-card';
    var image = document.createElement('img');
    image.className = 'cover';
    image.alt = '';
    image.loading = 'lazy';
    if (album.coverArt) image.src = api.coverUrl(album.coverArt);
    var name = document.createElement('span');
    name.className = 'card-title';
    name.textContent = album.name || 'Álbum sin título';
    var artist = document.createElement('span');
    artist.className = 'card-subtitle';
    artist.textContent = album.artist || 'Artista desconocido';
    button.appendChild(image);
    button.appendChild(name);
    button.appendChild(artist);
    button.addEventListener('click', function () { openAlbum(album); });
    items.appendChild(button);
  }

  function trackRow(track, fallbackArtist) {
    var row = document.createElement('div');
    row.className = 'track-row';
    var card = document.createElement('div');
    card.className = 'library-card';
    var name = document.createElement('span');
    name.className = 'card-title';
    name.textContent = (track.track ? track.track + '. ' : '') + (track.title || 'Canción sin título');
    var artist = document.createElement('span');
    artist.className = 'card-subtitle';
    artist.textContent = track.artist || fallbackArtist || '';
    card.appendChild(name);
    card.appendChild(artist);
    row.appendChild(card);

    var play = document.createElement('button');
    play.type = 'button';
    play.className = 'track-play';
    play.textContent = '▶';
    play.setAttribute('aria-label', 'Reproducir ' + (track.title || 'canción'));
    play.addEventListener('click', function () { SonarisKVPlayer.play(track, api); });
    row.appendChild(play);

    var favorite = document.createElement('button');
    var isStarred = Boolean(track.starred);
    function updateFavoriteButton() {
      favorite.className = 'track-favorite' + (isStarred ? ' is-active' : '');
      favorite.textContent = isStarred ? '★' : '☆';
      favorite.setAttribute('aria-label', (isStarred ? 'Quitar de' : 'Añadir a') + ' favoritos: ' +
        (track.title || 'canción'));
      favorite.setAttribute('aria-pressed', String(isStarred));
    }
    favorite.type = 'button';
    updateFavoriteButton();
    favorite.addEventListener('click', function () {
      favorite.disabled = true;
      api.setStarred(track.id, !isStarred).then(function () {
        isStarred = !isStarred;
        track.starred = isStarred ? new Date().toISOString() : null;
        updateFavoriteButton();
        setMessage(isStarred ? 'Añadida a favoritos' : 'Quitada de favoritos');
        if (!isStarred && activeSection === 'favorites') row.remove();
      }).catch(showError).then(function () {
        favorite.disabled = false;
      });
    });
    row.appendChild(favorite);

    if (track.duration) {
      var duration = document.createElement('span');
      duration.className = 'track-duration';
      duration.textContent = Math.floor(track.duration / 60) + ':' + ('0' + (track.duration % 60)).slice(-2);
      row.appendChild(duration);
    }
    items.appendChild(row);
  }

  function showTracks(album) {
    clearItems();
    title.textContent = album.name || 'Canciones';
    backButton.hidden = false;
    var tracks = album.song || album.entry || [];
    if (!tracks.length) {
      setMessage('Este álbum no contiene canciones disponibles.');
      return;
    }
    setMessage(tracks.length + ' canciones');
    tracks.forEach(function (track) { trackRow(track, album.artist); });
  }

  function openAlbum(album) {
    returnToSection = activeSection;
    setMessage('Cargando canciones…');
    api.getAlbum(album.id).then(showTracks).catch(showError);
  }

  function showArtist(artist) {
    clearItems();
    title.textContent = artist.name || 'Artista';
    backButton.hidden = false;
    var albums = artist.album || [];
    if (!albums.length) {
      setMessage('No se encontraron álbumes para este artista.');
      return;
    }
    albums.forEach(albumCard);
    setMessage(albums.length + ' álbumes');
  }

  function showError(error) {
    setMessage(error && error.message ? error.message : 'No se pudo completar la solicitud.');
  }

  function loadSection(section) {
    activeSection = section;
    backButton.hidden = true;
    clearItems();
    setMessage('Cargando…');
    var loader;
    if (section === 'albums') {
      title.textContent = 'Álbumes recientes';
      loader = api.getAlbums().then(function (albums) {
        albums.forEach(albumCard);
        setMessage(albums.length ? albums.length + ' álbumes' : 'No se encontraron álbumes.');
      });
    } else if (section === 'artists') {
      title.textContent = 'Artistas';
      loader = api.getArtists().then(function (groups) {
        groups.forEach(function (group) {
          (group.artist || []).forEach(function (artist) {
            textButton(artist.name, artist.albumCount ? artist.albumCount + ' álbumes' : '', function () {
              returnToSection = 'artists';
              setMessage('Cargando álbumes…');
              api.getArtist(artist.id).then(showArtist).catch(showError);
            });
          });
        });
        setMessage('Artistas de la biblioteca');
      });
    } else if (section === 'genres') {
      title.textContent = 'Géneros';
      loader = api.getGenres().then(function (genres) {
        genres.forEach(function (genre) { textButton(genre.value, genre.songCount + ' canciones', function () {
          document.getElementById('search-query').value = genre.value;
          search(genre.value);
        }); });
        setMessage(genres.length ? genres.length + ' géneros' : 'No se encontraron géneros.');
      });
    } else {
      if (section === 'favorites') {
        title.textContent = 'Canciones favoritas';
        loader = api.getStarred().then(function (starred) {
          var songs = starred.song || [];
          songs.forEach(function (song) { trackRow(song); });
          setMessage(songs.length ? songs.length + ' canciones favoritas' : 'Aún no tienes canciones favoritas.');
        });
      } else {
        title.textContent = 'Listas de reproducción';
        loader = api.getPlaylists().then(function (playlists) {
          playlists.forEach(function (playlist) {
            textButton(playlist.name, (playlist.songCount || 0) + ' canciones', function () {
              returnToSection = 'playlists';
              setMessage('Cargando canciones…');
              api.getPlaylist(playlist.id).then(showTracks).catch(showError);
            });
          });
          setMessage(playlists.length ? playlists.length + ' listas' : 'No se encontraron listas.');
        });
      }
    }
    loader.catch(showError);
  }

  function renderSearch(result) {
    clearItems();
    backButton.hidden = false;
    title.textContent = 'Resultados de búsqueda';
    var songs = result.song || [];
    var albums = result.album || [];
    var artists = result.artist || [];
    albums.forEach(albumCard);
    songs.forEach(function (song) { trackRow(song); });
    artists.forEach(function (artist) { textButton(artist.name, 'Artista', function () {}); });
    var count = songs.length + albums.length + artists.length;
    setMessage(count ? count + ' resultados' : 'No se encontraron resultados.');
  }

  function search(query) {
    if (!query.trim()) return;
    returnToSection = activeSection;
    setMessage('Buscando…');
    api.search(query.trim()).then(renderSearch).catch(showError);
  }

  connectForm.addEventListener('submit', function (event) {
    event.preventDefault();
    var data = new FormData(connectForm);
    var serverUrl = String(data.get('serverUrl') || '').trim().replace(/\/+$/, '');
    var username = String(data.get('username') || '').trim();
    var password = String(data.get('password') || '');
    var error = document.getElementById('connect-error');
    error.textContent = '';
    if (!/^https?:\/\//i.test(serverUrl)) {
      error.textContent = 'La dirección debe comenzar con http:// o https://';
      return;
    }
    api = new SubsonicApi({ serverUrl: serverUrl, username: username, password: password });
    setStatus('Conectando…');
    connectForm.querySelector('button[type="submit"]').disabled = true;
    api.ping().then(function () {
      connectView.hidden = true;
      libraryView.hidden = false;
      setStatus('Conectado · ' + new URL(serverUrl).host);
      loadSection('albums');
    }).catch(function (connectionError) {
      error.textContent = connectionError.message + ' Comprueba la URL, el usuario y el acceso CORS del servidor.';
      setStatus('Sin conexión');
    }).then(function () {
      connectForm.querySelector('button[type="submit"]').disabled = false;
    });
  });

  document.querySelectorAll('.tab').forEach(function (tab) {
    tab.addEventListener('click', function () {
      document.querySelectorAll('.tab').forEach(function (item) { item.classList.remove('is-active'); });
      tab.classList.add('is-active');
      loadSection(tab.dataset.section);
    });
  });

  document.getElementById('search-form').addEventListener('submit', function (event) {
    event.preventDefault();
    search(document.getElementById('search-query').value);
  });

  backButton.addEventListener('click', function () {
    var section = returnToSection;
    document.querySelectorAll('.tab').forEach(function (tab) {
      var active = tab.dataset.section === section;
      tab.classList.toggle('is-active', active);
    });
    loadSection(section);
  });

  document.getElementById('disconnect-button').addEventListener('click', function () {
    SonarisKVPlayer.stop();
    api = null;
    connectForm.reset();
    libraryView.hidden = true;
    connectView.hidden = false;
    setStatus('Sin conexión');
    document.getElementById('server-url').focus();
  });

  document.addEventListener('keydown', function (event) {
    if ((event.key === 'Escape' || event.keyCode === 10009) && !libraryView.hidden && !backButton.hidden) {
      backButton.click();
      return;
    }

    var directions = { ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down' };
    var direction = directions[event.key];
    if (!direction || event.target.matches('input, textarea, select')) return;
    var candidates = Array.prototype.slice.call(document.querySelectorAll(
      'button:not([disabled]), input:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])'
    )).filter(function (element) {
      return !element.hidden && element.getClientRects().length > 0;
    });
    var current = document.activeElement;
    var currentRect = current.getBoundingClientRect();
    var currentX = currentRect.left + currentRect.width / 2;
    var currentY = currentRect.top + currentRect.height / 2;
    var nearest = null;
    var nearestScore = Infinity;
    candidates.forEach(function (candidate) {
      if (candidate === current) return;
      var rect = candidate.getBoundingClientRect();
      var x = rect.left + rect.width / 2;
      var y = rect.top + rect.height / 2;
      var dx = x - currentX;
      var dy = y - currentY;
      var primary = direction === 'left' ? -dx : direction === 'right' ? dx :
        direction === 'up' ? -dy : dy;
      if (primary <= 0) return;
      var secondary = direction === 'left' || direction === 'right' ? Math.abs(dy) : Math.abs(dx);
      var score = primary + secondary * 2.5;
      if (score < nearestScore) {
        nearest = candidate;
        nearestScore = score;
      }
    });
    if (nearest) {
      event.preventDefault();
      nearest.focus();
    }
  });
})();
