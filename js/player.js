(function (root) {
  'use strict';

  var audio = document.createElement('audio');
  audio.preload = 'none';
  var mix = root.SonarisMix;
  var bindings = [];
  function onAudio(event, listener) {
    bindings.push([event, listener]);
    audio.addEventListener(event, listener);
  }
  function swapAudio(nextAudio) {
    var old = audio;
    audio = nextAudio;
    audio.muted = old.muted;
    bindings.forEach(function (pair) {
      old.removeEventListener(pair[0], pair[1]);
      audio.addEventListener(pair[0], pair[1]);
    });
    if (old.parentNode) old.parentNode.replaceChild(audio, old);
    if (root.SonarisDiagnostic) root.SonarisDiagnostic.attachAudio(audio);
  }
  if (mix) {
    onAudio('seeking', mix.cancel);
    onAudio('pause', function () { if (!audio.ended) mix.cancel(); });
  }
  var bar = document.getElementById('player-bar');
  var title = document.getElementById('player-title');
  var artist = document.getElementById('player-artist');
  var album = document.getElementById('player-album');
  var fullArtist = document.getElementById('full-player-artist');
  var fullAlbum = document.getElementById('full-player-album');
  var message = document.getElementById('playback-message');
  var playButton = document.getElementById('play-toggle');
  var previousButton = document.getElementById('previous-track');
  var nextButton = document.getElementById('next-track');
  var shuffleButton = document.getElementById('shuffle-toggle');
  var repeatButton = document.getElementById('repeat-toggle');
  var queueButton = document.getElementById('queue-open');
  var fullPlayerButton = document.getElementById('full-player-open');
  var cover = document.getElementById('player-cover');
  var seekBar = document.getElementById('seek-bar');
  var timeLabel = document.getElementById('playback-time');
  var elapsedLabel = document.getElementById('elapsed-time');
  var fullCover = document.getElementById('full-player-cover');
  var fullPlayButton = document.getElementById('full-toggle');
  var fullSeekBar = document.getElementById('full-seek');
  var volumeButton = document.getElementById('volume-mute');
  var volumeSlider = document.getElementById('volume-control');
  var repeatOneMark = document.getElementById('repeat-one-mark');
  var lyricsContent = document.getElementById('lyrics-content');
  var transcodeButton = document.getElementById('transcode-button');
  var lyricsService = root.SonarisKVLyrics ? root.SonarisKVLyrics.create() : null;
  var playbackMessageTimer = null;
  var PLAYBACK_MESSAGE_DURATION_MS = 4500;
  var currentTrack = null;
  var pendingQueue = [];
  var currentQueueEntry = null;
  var originalQueue = [];
  var previousQueueEntries = [];
  var playedQueueEntries = [];
  var removedQueueEntries = [];
  var queueEntryId = 0;
  var shuffle = false;
  var repeat = 'off';
  var volume = Number(volumeSlider.value) / 100;
  var previousVolume = volume || 0.8;
  var activeSeekBar = null;
  var playbackLocked = false;
  var synchronizedPlayback = null;
  var positionSeconds = 0;
  var queueListener = null;
  var playbackListener = null;
  var playStateListener = null;
  var lyricsListener = null;
  var contextHandler = null;
  var recentTracks = [];
  var currentApi = null;
  var loaded = false;
  var fallbackUsed = false;
  var nowPlayingSent = false;
  var trackFinished = false;
  var scrobbled = false;
  var scrobblePending = false;
  var nextScrobbleAttempt = 0;
  var trackStartedAt = 0;
  var playbackGeneration = 0;
  var listenedSeconds = 0;
  var lastObservedPosition = null;
  var pausedPosition = null;
  var lastObservedAt = 0;
  var trackHadSeek = false;
  var listenEventId = null;
  var connectStartedAt = 0;
  var connectPlaying = false;
  var connectWaiting = false;
  onAudio('playing', function () { connectPlaying = true; });
  onAudio('pause', function () { connectPlaying = false; });
  // Listen guarda totales acumulados. Navidrome mantiene su reloj y umbral propios.
  var activeSeconds = 0;
  var activePosition = null;
  var activeAt = 0;
  var savedSeconds = 0;
  var listenRetryAfter = 0;
  var currentLyrics = null;
  var lyricsStatus = 'empty';
  var plainLyrics = '';
  var lyricNodes = [];
  var activeLyricIndex = -1;
  var volumePreferenceKey = null;

  function setMessage(text) {
    if (playbackMessageTimer !== null) {
      root.clearTimeout(playbackMessageTimer);
      playbackMessageTimer = null;
    }
    message.textContent = text || '';
    message.hidden = !text;
    if (!text) return;
    playbackMessageTimer = root.setTimeout(function () {
      playbackMessageTimer = null;
      message.textContent = '';
      message.hidden = true;
    }, PLAYBACK_MESSAGE_DURATION_MS);
  }
  function setPlayButton(isPlaying) {
    [playButton, fullPlayButton].forEach(function (button) {
      button.setAttribute('data-playing', String(Boolean(isPlaying)));
      button.setAttribute('aria-label', isPlaying ? 'Pausar' : 'Reproducir');
      button.setAttribute('title', isPlaying ? 'Pausar' : 'Reproducir');
    });
    if (playStateListener) playStateListener(Boolean(isPlaying));
  }

  function updateVolumeControls() {
    var isMuted = volume === 0;
    volumeSlider.value = String(Math.round(volume * 100));
    volumeSlider.style.setProperty('--volume-progress', volume * 100 + '%');
    volumeButton.setAttribute('aria-label', isMuted ? 'Activar sonido' : 'Silenciar');
    volumeButton.setAttribute('aria-pressed', String(isMuted));
    volumeButton.setAttribute('data-muted', String(isMuted));
    volumeButton.setAttribute('title', isMuted ? 'Activar sonido' : 'Silenciar');
  }

  function warnVolumePreference(error) {
    if (root.console && typeof root.console.warn === 'function') {
      root.console.warn('No se pudo guardar la preferencia de volumen.', error);
    }
  }

  function setVolume(value) {
    var nextVolume = Math.max(0, Math.min(1, Number(value) / 100));
    if (!isFinite(nextVolume)) return;
    if (nextVolume > 0) previousVolume = nextVolume;
    volume = nextVolume;
    audio.volume = volume;
    updateVolumeControls();
    if (volumePreferenceKey) {
      try {
        root.localStorage.setItem(volumePreferenceKey, String(Math.round(volume * 100)));
      } catch (error) {
        volumePreferenceKey = null;
        warnVolumePreference(error);
      }
    }
  }

  function setVolumePreferenceContext(serverUrl, username) {
    var normalizedServer = String(serverUrl || '').trim().replace(/\/+$/, '');
    var normalizedUsername = String(username || '').trim();
    if (!normalizedServer || !normalizedUsername) {
      volumePreferenceKey = null;
      warnVolumePreference(new Error('Se requiere el servidor y el usuario para cargar el volumen guardado.'));
      setVolume(50);
      return;
    }

    volumePreferenceKey = 'sonaris-kv.volume.v1.' +
      encodeURIComponent(normalizedServer) + '.' + encodeURIComponent(normalizedUsername);
    try {
      if (!root.localStorage) throw new Error('El almacenamiento local no está disponible.');
      var savedVolume = root.localStorage.getItem(volumePreferenceKey);
      var parsedVolume = savedVolume === null ? 50 : Number(savedVolume);
      if (!isFinite(parsedVolume) || parsedVolume < 0 || parsedVolume > 100) {
        parsedVolume = 50;
      }
      setVolume(parsedVolume);
    } catch (error) {
      volumePreferenceKey = null;
      warnVolumePreference(error);
      setVolume(50);
    }
  }

  function getDuration() {
    if (loaded && isFinite(audio.duration)) return audio.duration;
    return Math.max(0, Number(currentTrack && currentTrack.duration) || 0);
  }

  // Un stream transcodificado anuncia duración infinita: vale la de la biblioteca.
  function knownDuration(duration) {
    return duration > 0 && isFinite(duration) ? duration : getDuration();
  }

  function showSeekPreview(value) {
    var fraction = Math.max(0, Math.min(1000, Number(value) || 0)) / 1000;
    var duration = getDuration();
    var previewPosition = duration * fraction;
    seekBar.value = String(Math.round(fraction * 1000));
    fullSeekBar.value = seekBar.value;
    seekBar.style.setProperty('--seek-progress', fraction * 100 + '%');
    fullSeekBar.style.setProperty('--seek-progress', fraction * 100 + '%');
    elapsedLabel.textContent = clock(previewPosition);
    document.getElementById('full-elapsed').textContent = clock(previewPosition);
    timeLabel.textContent = clock(duration);
  }

  function bindSeekBar(control) {
    ['pointerdown', 'mousedown', 'touchstart', 'keydown'].forEach(function (eventName) {
      control.addEventListener(eventName, function () {
        activeSeekBar = control;
        control._seekStartValue = control.value;
      });
    });
    control.addEventListener('input', function () {
      activeSeekBar = control;
      showSeekPreview(control.value);
    });
    control.addEventListener('change', function () {
      if (activeSeekBar !== control) return;
      seek(control.value);
      activeSeekBar = null;
      showSeekPreview(control.value);
    });
    ['pointerup', 'mouseup', 'touchend', 'touchcancel'].forEach(function (eventName) {
      control.addEventListener(eventName, function () {
        if (activeSeekBar !== control) return;
        if (String(control.value) !== String(control._seekStartValue)) {
          seek(control.value);
          showSeekPreview(control.value);
        } else {
          updateProgress(positionSeconds, getDuration());
        }
        activeSeekBar = null;
      });
    });
  }

  function paintBarArt(source) {
    if (!bar || !bar.style || typeof bar.style.setProperty !== 'function') return;
    bar.style.setProperty('--player-art',
      source ? 'url("' + String(source).replace(/"/g, '%22') + '")' : 'none');
  }

  function setCoverImage(image, id, size) {
    image._coverGeneration = (image._coverGeneration || 0) + 1;
    var generation = image._coverGeneration;
    var refreshed = false;
    image.hidden = false;
    image.classList.remove('cover-fallback');
    if (image === cover) paintBarArt('');
    image.onload = function () {
      if (generation !== image._coverGeneration) return;
      image.classList.remove('cover-fallback');
      if (image === cover) paintBarArt(image.src);
    };
    image.onerror = function () {
      if (generation !== image._coverGeneration) return;
      if (id && currentApi && typeof currentApi.coverUrl === 'function' && !refreshed) {
        refreshed = true;
        image.src = currentApi.coverUrl(id, size, true);
        return;
      }
      image.onerror = null;
      image.removeAttribute('src');
      image.classList.add('cover-fallback');
    };
    if (id && currentApi) {
      image.src = currentApi.coverUrl(id, size);
    } else {
      image.removeAttribute('src');
      image.classList.add('cover-fallback');
    }
  }

  function clock(seconds) {
    seconds = Math.max(0, Math.floor(seconds || 0));
    return Math.floor(seconds / 60) + ':' + ('0' + (seconds % 60)).slice(-2);
  }

  function updateProgress(position, duration) {
    position = Math.max(0, Number(position) || 0);
    duration = knownDuration(duration);
    positionSeconds = position;
    accumulatePlayedSeconds(position);
    if (!activeSeekBar) {
      seekBar.value = duration ? Math.round((position / duration) * 1000) : 0;
      fullSeekBar.value = seekBar.value;
      seekBar.style.setProperty('--seek-progress', (duration ? position / duration * 100 : 0) + '%');
      fullSeekBar.style.setProperty('--seek-progress', (duration ? position / duration * 100 : 0) + '%');
      elapsedLabel.textContent = clock(position);
      document.getElementById('full-elapsed').textContent = clock(position);
      document.getElementById('full-duration').textContent = clock(duration);
      timeLabel.textContent = clock(duration);
    }
    updateActiveLyric(position);
    maybeScrobble(position, duration, false);
  }

  function updateActiveLyric(position) {
    if (!currentLyrics || !currentLyrics.lines.length) return;
    var index = root.SonarisKVLyrics.activeLine(currentLyrics.lines, position);
    if (index === activeLyricIndex) return;
    if (activeLyricIndex >= 0 && lyricNodes[activeLyricIndex]) {
      lyricNodes[activeLyricIndex].className = 'lyrics-line';
    }
    activeLyricIndex = index;
    notifyLyrics();
    if (index < 0 || !lyricNodes[index]) return;
    var active = lyricNodes[index];
    active.className = 'lyrics-line is-current';
    lyricsContent.scrollTop = Math.max(0, active.offsetTop - lyricsContent.offsetTop -
      lyricsContent.clientHeight / 3);
  }

  function loadLyrics(track, generation) {
    currentLyrics = null;
    plainLyrics = '';
    lyricNodes = [];
    activeLyricIndex = -1;
    lyricsStatus = track ? 'loading' : 'empty';
    lyricsContent.textContent = track ? 'Buscando letras automáticamente…' : '';
    notifyLyrics();
    if (!track) return;
    if (!lyricsService) {
      lyricsStatus = 'unavailable';
      lyricsContent.textContent = 'Las letras no están disponibles en esta versión.';
      notifyLyrics();
      return;
    }
    lyricsService.get(track, currentApi).then(function (result) {
      if (generation !== playbackGeneration || currentTrack !== track) return;
      lyricsContent.textContent = '';
      if (result.instrumental) {
        lyricsStatus = 'instrumental';
        lyricsContent.textContent = 'Canción instrumental.';
        notifyLyrics();
        return;
      }
      var lines = root.SonarisKVLyrics.parseLrc(result.syncedLyrics);
      if (lines.length) {
        currentLyrics = { lines: lines };
        lyricsStatus = 'synced';
        lines.forEach(function (line) {
          var element = document.createElement('span');
          element.className = 'lyrics-line';
          element.textContent = line.text || '\u00a0';
          lyricsContent.appendChild(element);
          lyricNodes.push(element);
        });
        notifyLyrics();
        updateActiveLyric(positionSeconds);
      } else if (result.plainLyrics) {
        lyricsStatus = 'plain';
        plainLyrics = result.plainLyrics;
        lyricsContent.textContent = result.plainLyrics;
        notifyLyrics();
      } else if (result.unavailableSources && result.unavailableSources.length) {
        lyricsStatus = 'unavailable';
        lyricsContent.textContent = 'No se pudieron consultar todas las fuentes de letras.';
        notifyLyrics();
      } else {
        lyricsStatus = 'unavailable';
        lyricsContent.textContent = 'No hay letras disponibles para esta canción.';
        notifyLyrics();
      }
    }).catch(function () {
      if (generation === playbackGeneration && currentTrack === track) {
        lyricsStatus = 'unavailable';
        lyricsContent.textContent = 'No se pudieron obtener las letras en este momento.';
        notifyLyrics();
      }
    });
  }

  function maybeScrobble(position, duration, completed) {
    if (!currentTrack) return;
    duration = knownDuration(duration);
    if (completed && trackStartedAt) countListenTime(position);
    submitListenScrobble(duration, completed);
    if (completed && !trackHadSeek && duration > 0) listenedSeconds = Math.max(listenedSeconds, duration);
    if (duration <= 0 || listenedSeconds < Math.min(duration / 2, 240)) return;

    if (connectWaiting || scrobbled || scrobblePending || Date.now() < nextScrobbleAttempt) return;

    var trackId = currentTrack.id;
    var generation = playbackGeneration;
    scrobblePending = true;
    nextScrobbleAttempt = Date.now() + 30000;
    currentApi.scrobble(trackId, trackStartedAt || Date.now(), true).then(function () {
      if (generation !== playbackGeneration) return;
      scrobbled = true;
      setMessage('Escucha registrada en Navidrome');
    }).catch(function (error) {
      if (generation !== playbackGeneration) return;
      setMessage('No se pudo registrar la escucha: ' + error.message);
    }).then(function () {
      if (generation === playbackGeneration) scrobblePending = false;
    });
  }

  function startPlaybackClock(position) {
    trackStartedAt = connectStartedAt || Date.now();
    connectStartedAt = 0;
    lastObservedPosition = Math.max(0, Number(position) || 0);
    lastObservedAt = Date.now();
    activePosition = lastObservedPosition;
    activeAt = lastObservedAt;
    // Entrar a mitad de canción (Ritmo) no permite acreditarla entera al terminar.
    if (lastObservedPosition > 1) trackHadSeek = true;
  }

  function countListenTime(position) {
    var now = Date.now();
    if (activePosition !== null && trackStartedAt && isFinite(position)) {
      var delta = position - activePosition;
      // No contar saltos, el tiempo en pausa ni los cortes de red.
      if (delta > 0 && delta <= Math.max(1.25, (now - activeAt) / 1000 * 1.1 + 0.25)) {
        activeSeconds += delta;
      }
    }
    activePosition = position;
    activeAt = now;
  }

  function saveListenTime() {
    if (!currentTrack || !trackStartedAt) return;
    if (loaded && !audio.seeking && (!audio.paused || audio.ended)) countListenTime(audio.currentTime);
    submitListenScrobble(getDuration(), true);
  }

  function accumulatePlayedSeconds(position) {
    var now = Date.now();
    var playing = loaded && !audio.paused;
    if ((playing || audio.ended) && trackStartedAt) countListenTime(position);
    else activePosition = null;
    if (!playing || !trackStartedAt) {
      var previous = lastObservedPosition !== null ? lastObservedPosition : pausedPosition;
      if (previous !== null) {
        if (Math.abs(position - previous) > 3) trackHadSeek = true;
        pausedPosition = position;
      }
      lastObservedPosition = null;
      lastObservedAt = now;
      return;
    }

    pausedPosition = null;
    if (lastObservedPosition !== null) {
      var positionDelta = position - lastObservedPosition;
      var elapsed = Math.max(0, (now - lastObservedAt) / 1000);
      if (positionDelta > 0 && positionDelta <= Math.max(3, elapsed * 2.5)) {
        listenedSeconds += positionDelta;
      } else if (positionDelta < 0 || positionDelta > Math.max(3, elapsed * 2.5)) {
        trackHadSeek = true;
      }
    }
    lastObservedPosition = position;
    lastObservedAt = now;
  }

  function createEventId() {
    var bytes = new Uint8Array(16);
    var secureRandomAvailable = false;
    if (root.crypto && root.crypto.getRandomValues) {
      try {
        root.crypto.getRandomValues(bytes);
        secureRandomAvailable = true;
      } catch (error) {
        secureRandomAvailable = false;
      }
    }
    if (!secureRandomAvailable) {
      for (var index = 0; index < bytes.length; index += 1) {
        bytes[index] = Math.floor(Math.random() * 256);
      }
    }
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    var hex = Array.prototype.map.call(bytes, function (value) {
      return ('0' + value.toString(16)).slice(-2);
    }).join('');
    return hex.slice(0, 8) + '-' + hex.slice(8, 12) + '-' + hex.slice(12, 16) +
      '-' + hex.slice(16, 20) + '-' + hex.slice(20);
  }

  function submitListenScrobble(duration, flush) {
    // Más de 20 minutos no es una canción: Listen no la guarda.
    // No redondear 29,9 s hasta el umbral. Al cerrar sí conservar el último segundo.
    var seconds = Math.min(86400, flush && activeSeconds >= 30 ?
      Math.round(activeSeconds) : Math.floor(activeSeconds + 0.000001));
    if (!(duration > 0) || Math.round(duration) > 1200 || activeSeconds < 30 ||
        seconds <= savedSeconds || (!flush && savedSeconds && seconds < savedSeconds + 15) ||
        !root.SonarisListen || typeof root.SonarisListen.submit !== 'function') return;
    if (!flush && Date.now() < listenRetryAfter) return;
    var previous = savedSeconds;
    savedSeconds = seconds;
    var track = currentTrack;
    var generation = playbackGeneration;
    root.SonarisListen.submit({
      event_id: listenEventId,
      progress: true,
      track_id: String(track.id),
      title: track.title || 'Canción sin título',
      artist: track.artist || 'Artista desconocido',
      main_artist: track.artists && track.artists[0] && track.artists[0].name || null,
      album: track.album || '',
      artist_id: track.artistId ? String(track.artistId) : null,
      album_id: track.albumId ? String(track.albumId) : null,
      version: track.version || null,
      duration_seconds: Math.max(1, Math.round(duration)),
      listened_seconds: seconds,
      started_at: new Date(trackStartedAt || Date.now()).toISOString(),
      scrobbled_at: new Date(Math.max(Date.now(), trackStartedAt || 0)).toISOString()
    }).then(function (status) {
      if (generation !== playbackGeneration) return;
      if (status && status.error && root.console && typeof root.console.warn === 'function') {
        root.console.warn('La escucha quedó pendiente de sincronización con Sonaris Listen.', status.error);
      }
    }).catch(function (error) {
      if (generation !== playbackGeneration || savedSeconds !== seconds) return;
      savedSeconds = previous;
      listenRetryAfter = Date.now() + 5000;
      setMessage('No se pudo guardar la escucha: ' + error.message);
    });
  }

  function reportNowPlaying() {
    if (!currentTrack || !currentApi || nowPlayingSent) return;
    nowPlayingSent = true;
    var generation = playbackGeneration;
    currentApi.scrobble(currentTrack.id, trackStartedAt || Date.now(), false).catch(function (error) {
      if (generation !== playbackGeneration) return;
      setMessage('Navidrome no pudo actualizar la reproducción: ' + error.message);
    });
  }

  function showPlaybackError(error) {
    if (error && error.name === 'AbortError') return;
    var detail = error && error.message ? error.message : String(error || 'Error desconocido');
    setMessage('No se pudo reproducir: ' + detail);
    transcodeButton.hidden = fallbackUsed;
  }

  // En Ritmo el audio se coloca en el punto del anfitrión en cuanto hay metadatos, antes de que
  // suene nada: empezar desde 0:00 y saltar después se oye como un tropiezo.
  var startPending = false;
  // Pista cargada sin reproducir (se quitó la actual estando en pausa).
  var deferredStart = false;

  function applySyncStart() {
    if (!startPending) return;
    startPending = false;
    var target = syncRef ? hostPosition() : (synchronizedPlayback ? synchronizedPlayback.positionSeconds : 0);
    if (target > 0.3) audio.currentTime = isFinite(audio.duration) ? clampToTrack(target) : target;
  }

  function loadAudio(compatibilityStream) {
    loaded = true;
    var previousAudio = audio;
    var generation = playbackGeneration;
    var overlap = mix && mix.prepare(audio, currentTrack, swapAudio, !synchronizedPlayback && !deferredStart);
    var adopted = previousAudio !== audio && !audio.paused;
    if (adopted) {
      activeSeconds = overlap;
      listenedSeconds = overlap;
      connectPlaying = true;
      connectStartedAt = Date.now() - overlap * 1000;
    } else audio.src = currentApi.streamUrl(currentTrack.id, compatibilityStream ?
      { format: 'mp3', maxBitRate: 320 } : undefined);
    audio.volume = volume;
    startPending = Boolean(synchronizedPlayback);
    if (deferredStart) {
      setPlayButton(false);
      setMessage('');
      return;
    }
    var source = audio;
    (adopted ? Promise.resolve() : audio.play()).then(function () {
      if (generation !== playbackGeneration || source !== audio || !loaded) return;
      if (synchronizedPlayback) {
        applySyncStart();
        if (!synchronizedPlayback.isPlaying) audio.pause();
      }
      startPlaybackClock(synchronizedPlayback ? synchronizedPlayback.positionSeconds : overlap || 0);
      if (overlap) trackHadSeek = false;
      reportNowPlaying();
      setPlayButton(!synchronizedPlayback || synchronizedPlayback.isPlaying);
      transcodeButton.hidden = true;
      setMessage('');
    }).catch(function (error) {
      if (generation === playbackGeneration && source === audio) showPlaybackError(error);
    });
  }

  function updateTrackDisplay(track) {
    var trackTitle = track.title || 'Canción sin título';
    title.textContent = trackTitle;
    title.setAttribute('aria-label', 'Abrir Canción actual: ' + trackTitle);
    cover.setAttribute('aria-label', 'Abrir Canción actual: ' + trackTitle);
    artist.textContent = track.artist || '';
    artist.hidden = !track.artist;
    artist.disabled = !track.artistId;
    album.textContent = track.album || '';
    album.hidden = !track.album;
    album.disabled = !track.albumId;
    fullArtist.textContent = track.artist || '';
    fullArtist.hidden = !track.artist;
    fullArtist.disabled = !track.artistId;
    fullAlbum.textContent = track.album || '';
    fullAlbum.hidden = !track.album;
    fullAlbum.disabled = !track.albumId;
    var coverArt = track.coverArt || track.albumId;
    setCoverImage(cover, coverArt, 160);
    setCoverImage(fullCover, coverArt, 700);
    document.getElementById('full-player-title').textContent = track.title || 'Canción sin título';
    lyricsContent.textContent = '';
  }

  var queueRevision = 0;
  function notifyQueue() {
    if (mix && !audio.ended) mix.cancel();
    queueRevision += 1;
    if (queueListener) queueListener(pendingQueue.map(function (entry) { return entry.track; }), -1);
  }

  function notifyPlayback() {
    if (playbackListener) playbackListener(currentTrack, recentTracks.slice());
  }

  function notifyLyrics() {
    if (!lyricsListener) return;
    lyricsListener({
      track: currentTrack,
      lines: currentLyrics ? currentLyrics.lines : [],
      activeIndex: activeLyricIndex,
      plainLyrics: plainLyrics,
      status: lyricsStatus
    });
  }

  function startTrack(track, compatibilityStream, syncState, paused) {
    // Sin sesión (aún no se ha reproducido nada o ya se desconectó) no hay de dónde pedir el audio.
    if (!track || !currentApi) return;
    saveListenTime();
    playbackGeneration += 1;
    currentTrack = track;
    fallbackUsed = !!compatibilityStream;
    synchronizedPlayback = syncState || null;
    syncRef = syncState ? { position: syncState.positionSeconds, at: Date.now(), playing: syncState.isPlaying } : null;
    setSyncRate(1);
    nowPlayingSent = false;
    deferredStart = Boolean(paused);
    trackFinished = false;
    scrobbled = false;
    scrobblePending = false;
    nextScrobbleAttempt = 0;
    trackStartedAt = 0;
    listenedSeconds = 0;
    lastObservedPosition = null;
    pausedPosition = null;
    lastObservedAt = 0;
    trackHadSeek = false;
    connectPlaying = false;
    connectWaiting = Boolean(syncState && syncState.waitForSource);
    var relay = syncState && syncState.connect;
    connectStartedAt = relay && Number(relay.started) || 0;
    listenEventId = relay ? relay.event : createEventId();
    activeSeconds = 0;
    activePosition = null;
    savedSeconds = 0;
    if (relay) {
      activeSeconds = Number(relay.active) || 0;
      savedSeconds = Number(relay.saved) || 0;
      listenedSeconds = Number(relay.listened) || 0;
      scrobbled = Boolean(relay.scrobbled);
    }
    listenRetryAfter = 0;
    activeSeekBar = null;
    if (track.id && (!recentTracks.length || recentTracks[0].id !== track.id)) {
      recentTracks.unshift(track);
      if (recentTracks.length > 12) recentTracks.length = 12;
    }
    notifyPlayback();
    positionSeconds = 0;
    bar.hidden = false;
    updateTrackDisplay(track);
    loadLyrics(track, playbackGeneration);
    seekBar.value = 0;
    fullSeekBar.value = 0;
    seekBar.style.setProperty('--seek-progress', '0%');
    fullSeekBar.style.setProperty('--seek-progress', '0%');
    timeLabel.textContent = clock(track.duration);
    elapsedLabel.textContent = '0:00';
    document.getElementById('full-elapsed').textContent = '0:00';
    document.getElementById('full-duration').textContent = clock(track.duration);
    transcodeButton.hidden = true;
    setMessage('Preparando reproducción…');
    loadAudio(fallbackUsed);
  }

  function play(track, api, compatibilityStream) {
    if (playbackLocked || !api) return;
    currentApi = api;
    var entry = { id: ++queueEntryId, track: track, sourceIndex: 0 };
    originalQueue = [entry];
    pendingQueue = [];
    currentQueueEntry = entry;
    previousQueueEntries = [];
    playedQueueEntries = [entry];
    removedQueueEntries = [];
    notifyQueue();
    startTrack(track, compatibilityStream);
  }

  function makeQueueEntries(tracks) {
    return (tracks || []).map(function (track, index) {
      return { id: ++queueEntryId, track: track, sourceIndex: index };
    });
  }

  function shuffleEntries(entries) {
    var shuffled = entries.slice();
    for (var i = shuffled.length - 1; i > 0; i--) {
      var randomIndex = Math.floor(Math.random() * (i + 1));
      var value = shuffled[i];
      shuffled[i] = shuffled[randomIndex];
      shuffled[randomIndex] = value;
    }
    return shuffled;
  }

  function orderEntriesByTemplate(template, entries) {
    var remaining = entries.slice();
    var ordered = [];
    (template || []).forEach(function (entry) {
      var index = remaining.findIndex(function (candidate) { return candidate.id === entry.id; });
      if (index === -1) return;
      ordered.push(remaining.splice(index, 1)[0]);
    });
    return ordered.concat(remaining);
  }

  function queueEntryIds(entries) {
    return new Set((entries || []).map(function (entry) { return entry.id; }));
  }

  function rememberPlayed(entry) {
    if (!entry || playedQueueEntries.some(function (played) { return played.id === entry.id; })) return;
    playedQueueEntries.push(entry);
  }

  function collectPendingFromOriginal() {
    var candidates = pendingQueue.slice();
    var queuedIds = queueEntryIds(candidates);
    var playedIds = queueEntryIds(playedQueueEntries);
    var removedIds = queueEntryIds(removedQueueEntries);
    originalQueue.forEach(function (entry) {
      if (currentQueueEntry && entry.id === currentQueueEntry.id) return;
      if (queuedIds.has(entry.id) || playedIds.has(entry.id) || removedIds.has(entry.id)) return;
      candidates.push(entry);
      queuedIds.add(entry.id);
    });
    return candidates;
  }

  function pendingInCollectionOrder() {
    var pending = collectPendingFromOriginal();
    var currentSourceIndex = currentQueueEntry ? currentQueueEntry.sourceIndex : null;
    if (currentSourceIndex === null || currentSourceIndex < 0) {
      return orderEntriesByTemplate(originalQueue, pending);
    }

    var wrapsPlaylist = repeat === 'all';
    pending = pending.filter(function (entry) {
      if (entry.sourceIndex === null) return true;
      return entry.sourceIndex > currentSourceIndex ||
        (wrapsPlaylist && entry.sourceIndex < currentSourceIndex);
    });
    var template = originalQueue.slice(currentSourceIndex + 1);
    if (wrapsPlaylist) template = template.concat(originalQueue.slice(0, currentSourceIndex));
    return orderEntriesByTemplate(template, pending);
  }

  function repeatCycleEntries() {
    var removedIds = queueEntryIds(removedQueueEntries);
    var entries;
    if (shuffle) {
      entries = previousQueueEntries.concat(currentQueueEntry ? [currentQueueEntry] : []);
    } else {
      entries = originalQueue.slice();
      var knownIds = queueEntryIds(entries);
      previousQueueEntries.concat(currentQueueEntry ? [currentQueueEntry] : []).forEach(function (entry) {
        if (entry.sourceIndex !== null || knownIds.has(entry.id)) return;
        entries.push(entry);
        knownIds.add(entry.id);
      });
    }
    return entries.filter(function (entry) { return !removedIds.has(entry.id); });
  }

  function playQueue(tracks, api, startIndex, shuffleFromBeginning) {
    if (playbackLocked || !api) return;
    currentApi = api;
    originalQueue = makeQueueEntries(tracks);
    if (!originalQueue.length) {
      currentQueueEntry = null;
      pendingQueue = [];
      previousQueueEntries = [];
      playedQueueEntries = [];
      removedQueueEntries = [];
      notifyQueue();
      return;
    }
    var requestedIndex = Math.max(0, Math.min(Math.floor(Number(startIndex) || 0), originalQueue.length - 1));
    var randomizedStart = shuffleFromBeginning && shuffle;
    if (randomizedStart) {
      var firstRun = shuffleEntries(originalQueue);
      currentQueueEntry = firstRun[0];
      pendingQueue = firstRun.slice(1);
      previousQueueEntries = [];
    } else {
      currentQueueEntry = originalQueue[requestedIndex];
      previousQueueEntries = (shuffle || repeat === 'all') ? [] : originalQueue.slice(0, requestedIndex);
      pendingQueue = [];
    }
    playedQueueEntries = [currentQueueEntry];
    removedQueueEntries = [];
    if (!randomizedStart) {
      pendingQueue = shuffle ? shuffleEntries(originalQueue.filter(function (entry) {
        return entry.id !== currentQueueEntry.id;
      })) : pendingInCollectionOrder();
    }
    notifyQueue();
    startTrack(currentQueueEntry.track);
  }

  function playShuffledQueue(tracks, api, startIndex) {
    if (playbackLocked || !api) return;
    shuffle = true;
    updateShuffleButton();
    playQueue(tracks, api, startIndex, true);
  }

  function next(manual) {
    if (playbackLocked) return;
    if (repeat === 'one' && !manual && currentTrack) {
      startTrack(currentTrack);
      return;
    }
    if (pendingQueue.length) {
      if (currentQueueEntry) previousQueueEntries.push(currentQueueEntry);
      currentQueueEntry = pendingQueue.shift();
      rememberPlayed(currentQueueEntry);
      notifyQueue();
      startTrack(currentQueueEntry.track);
      return;
    }
    if (repeat === 'all') {
      var cycle = repeatCycleEntries();
      if (cycle.length) {
        currentQueueEntry = cycle[0];
        pendingQueue = cycle.slice(1);
        previousQueueEntries = [];
        playedQueueEntries = [currentQueueEntry];
        notifyQueue();
        startTrack(currentQueueEntry.track);
        return;
      }
    }
    if (!pendingQueue.length) {
      // «Siguiente» en la última: se detiene lo que suena, no solo el botón.
      if (loaded && !audio.paused) audio.pause();
      setPlayButton(false);
      setMessage('Reproducción finalizada');
    }
  }

  function previous() {
    if (playbackLocked) return;
    if (positionSeconds > 3) {
      seek(0);
      return;
    }
    if (previousQueueEntries.length) {
      var previousEntry = previousQueueEntries.pop();
      if (currentQueueEntry) pendingQueue.unshift(currentQueueEntry);
      currentQueueEntry = previousEntry;
      rememberPlayed(currentQueueEntry);
      notifyQueue();
      startTrack(currentQueueEntry.track);
      return;
    }
    if (repeat === 'all' && currentQueueEntry) {
      var cycle = repeatCycleEntries();
      if (cycle.length > 1) {
        currentQueueEntry = cycle[cycle.length - 1];
        pendingQueue = cycle.slice(0, -1);
        previousQueueEntries = [];
        playedQueueEntries = [currentQueueEntry];
        notifyQueue();
        startTrack(currentQueueEntry.track);
        return;
      }
    }
    if (!currentQueueEntry) {
      if (pendingQueue.length) {
        pendingQueue.unshift(pendingQueue.pop());
        notifyQueue();
      }
      return;
    }
    seek(0);
    return;
  }

  function finishTrack() {
    if (repeat === 'one') {
      startTrack(currentTrack);
      return;
    }
    if (pendingQueue.length || repeat === 'all') {
      next(false);
      return;
    }
    trackFinished = true;
    setPlayButton(false);
    setMessage('Reproducción finalizada');
  }

  function addToQueue(track) {
    if (playbackLocked) return;
    pendingQueue.push({ id: ++queueEntryId, track: track, sourceIndex: null });
    notifyQueue();
  }

  function insertNext(track) {
    if (playbackLocked || !track) return;
    pendingQueue.unshift({ id: ++queueEntryId, track: track, sourceIndex: null });
    notifyQueue();
  }

  function removeFromQueue(index) {
    if (playbackLocked) return;
    if (index < 0 || index >= pendingQueue.length) return;
    var removedEntry = pendingQueue.splice(index, 1)[0];
    if (removedEntry.sourceIndex !== null) removedQueueEntries.push(removedEntry);
    notifyQueue();
  }

  function moveInQueue(from, to) {
    if (playbackLocked) return;
    if (from < 0 || from >= pendingQueue.length || to < 0 || to >= pendingQueue.length || from === to) return;
    var moved = pendingQueue.splice(from, 1)[0];
    pendingQueue.splice(to, 0, moved);
    notifyQueue();
  }

  function setShuffle(enabled) {
    if (playbackLocked) return;
    var nextShuffle = Boolean(enabled);
    if (nextShuffle !== shuffle) {
      shuffle = nextShuffle;
      if (shuffle) {
        // Añadir las pistas de la colección que siguen sin reproducirse, incluso
        // si estaban antes de la seleccionada en el orden original.
        var playedIds = queueEntryIds(playedQueueEntries);
        previousQueueEntries = previousQueueEntries.filter(function (entry) { return playedIds.has(entry.id); });
        pendingQueue = shuffleEntries(collectPendingFromOriginal());
      } else {
        pendingQueue = pendingInCollectionOrder();
        var played = queueEntryIds(playedQueueEntries);
        previousQueueEntries = previousQueueEntries.filter(function (entry) { return played.has(entry.id); });
      }
      notifyQueue();
    }
    updateShuffleButton();
  }

  function updateShuffleButton() {
    shuffleButton.classList.toggle('is-active', shuffle);
    shuffleButton.setAttribute('aria-pressed', String(shuffle));
    shuffleButton.setAttribute('aria-label', shuffle ? 'Desactivar aleatorio' : 'Activar aleatorio');
    shuffleButton.setAttribute('title', shuffle ? 'Desactivar aleatorio' : 'Activar aleatorio');
  }

  function cycleRepeat() {
    if (playbackLocked) return;
    repeat = repeat === 'off' ? 'all' : repeat === 'all' ? 'one' : 'off';
    if (!shuffle) {
      pendingQueue = pendingInCollectionOrder();
      notifyQueue();
    }
    paintRepeat();
  }

  function paintRepeat() {
    repeatOneMark.hidden = repeat !== 'one';
    repeatButton.classList.toggle('is-active', repeat !== 'off');
    repeatButton.setAttribute('aria-pressed', String(repeat !== 'off'));
    repeatButton.setAttribute('aria-label', repeat === 'one' ? 'Repetir canción' :
      repeat === 'all' ? 'Repetir playlist' : 'Repetición desactivada');
    repeatButton.setAttribute('title', repeat === 'one' ? 'Repetir canción' :
      repeat === 'all' ? 'Repetir playlist' : 'Repetición desactivada');
  }

  function toggle() {
    if (playbackLocked) return;
    if (!currentTrack) return;
    if (audio.paused) {
      audio.play().then(function () { setPlayButton(true); }).catch(showPlaybackError);
    } else {
      audio.pause();
      setPlayButton(false);
    }
  }

  function seek(value) {
    if (playbackLocked) return;
    trackHadSeek = true;
    activePosition = null;
    var fraction = Math.max(0, Math.min(1000, Number(value) || 0)) / 1000;
    // Un stream transcodificado puede no tener duración finita.
    if (isFinite(audio.duration)) audio.currentTime = audio.duration * fraction;
  }

  function seekToPosition(targetSeconds) {
    if (playbackLocked || !currentTrack) return;
    trackHadSeek = true;
    activePosition = null;
    targetSeconds = Math.max(0, Number(targetSeconds) || 0);
    if (loaded && isFinite(audio.duration)) {
      audio.currentTime = Math.min(targetSeconds, Math.max(0, audio.duration - 1));
    }
  }

  function setPlaybackLocked(locked) {
    playbackLocked = Boolean(locked);
    if (!playbackLocked) endSync();
    [
      playButton, fullPlayButton, previousButton, nextButton, shuffleButton, repeatButton,
      document.getElementById('full-previous'), document.getElementById('full-next'),
      seekBar, fullSeekBar
    ].forEach(function (control) {
      control.disabled = playbackLocked;
    });
  }

  function setPlayingState(shouldPlay) {
    if (!currentTrack) return;
    if (loaded) {
      if (shouldPlay && audio.paused) audio.play().catch(showPlaybackError);
      else if (!shouldPlay && !audio.paused) audio.pause();
    }
    setPlayButton(Boolean(shouldPlay));
  }

  // Seguimiento del anfitrión (Ritmo). En vez de saltar cada vez que hay diferencia, el invitado
  // acelera o frena un poco (como mucho un 8 %, sin cambiar el tono) hasta alcanzarlo, y solo
  // salta si la diferencia es grande. La posición del anfitrión se extrapola con el reloj local,
  // así se sigue corrigiendo entre una actualización de Listen y la siguiente.
  // La medición de la latencia tiene ruido (cientos de ms en datos móviles). Para no cambiar de
  // velocidad por cada vibración: zona muerta amplia, velocidades fijas, un tiempo mínimo entre
  // cambios y una referencia que filtra el ruido en vez de seguir cada muestra.
  var SYNC_START = 0.3;
  var SYNC_SETTLED = 0.08;
  var SYNC_RATE_SMALL = 0.04;
  var SYNC_RATE_BIG = 0.07;
  var SYNC_RATE_MIN_MS = 2000;
  var SYNC_SMOOTH = 0.5;
  var SYNC_ADOPT = 0.6;
  var lastRateChangeAt = 0;
  var SYNC_HARD = 1.0;
  var SYNC_HARD_COOLDOWN_MS = 3000;
  var SYNC_PAUSED_TOLERANCE = 0.3;
  var syncRef = null;
  var lastHardSeekAt = 0;

  function hostPosition() {
    return syncRef.position + (syncRef.playing ? (Date.now() - syncRef.at) / 1000 : 0);
  }

  function setSyncRate(rate) {
    if ((audio.playbackRate || 1) === rate) return;
    lastRateChangeAt = Date.now();
    try { audio.playbackRate = rate; } catch (error) { /* Sin cambio de velocidad en este navegador. */ }
  }

  // Nueva medida de la posición del anfitrión. Si solo difiere un poco de lo esperado es ruido de la
  // red: la referencia se acerca poco a poco. Si difiere mucho es un cambio real y se adopta entera.
  function updateSyncRef(position, playing) {
    if (syncRef && syncRef.playing && playing) {
      var gap = position - hostPosition();
      if (Math.abs(gap) <= SYNC_ADOPT) position = hostPosition() + gap * SYNC_SMOOTH;
    }
    syncRef = { position: position, at: Date.now(), playing: playing };
  }

  function endSync() {
    syncRef = null;
    setSyncRate(1);
  }

  function seekAudio(target) {
    audio.currentTime = target;
  }

  function followHost() {
    if (!syncRef || !loaded || !currentTrack) return;
    if (!syncRef.playing || audio.paused) {
      setSyncRate(1);
      return;
    }
    var drift = hostPosition() - audio.currentTime;
    var size = Math.abs(drift);
    if (size > SYNC_HARD) {
      setSyncRate(1);
      if (Date.now() - lastHardSeekAt > SYNC_HARD_COOLDOWN_MS && isFinite(audio.duration)) {
        lastHardSeekAt = Date.now();
        trackHadSeek = true;
        seekAudio(clampToTrack(hostPosition()));
      }
      return;
    }
    var rate = audio.playbackRate || 1;
    var wanted = 1;
    if (rate === 1) {
      if (size >= SYNC_START) wanted = 1 + (drift > 0 ? 1 : -1) * (size > 1 ? SYNC_RATE_BIG : SYNC_RATE_SMALL);
    } else if (size > SYNC_SETTLED && (drift > 0) === (rate > 1)) {
      // Sigue corrigiendo hasta quedar casi igualado.
      wanted = 1 + (drift > 0 ? 1 : -1) * (size > 1 ? SYNC_RATE_BIG : SYNC_RATE_SMALL);
    }
    // Volver a la velocidad normal es inmediato; empezar o cambiar de ritmo espera un poco.
    if (wanted !== 1 && wanted !== rate && Date.now() - lastRateChangeAt < SYNC_RATE_MIN_MS) return;
    setSyncRate(wanted);
  }

  function clampToTrack(target) {
    var length = getDuration();
    return length ? Math.min(target, Math.max(0, length - 1)) : target;
  }

  function setSynchronizedQueue(tracks) {
    originalQueue = makeQueueEntries(tracks);
    pendingQueue = originalQueue.slice();
    currentQueueEntry = null;
    previousQueueEntries = [];
    playedQueueEntries = [];
    removedQueueEntries = [];
    notifyQueue();
  }

  function setSynchronizedPlayback(track, api, targetPositionSeconds, shouldPlay, upcomingTracks) {
    if (!track || !track.id) return;
    targetPositionSeconds = Math.max(0, Number(targetPositionSeconds) || 0);
    currentApi = api;
    var syncState = {
      positionSeconds: targetPositionSeconds,
      isPlaying: Boolean(shouldPlay)
    };
    var synchronizedQueue = [track].concat(upcomingTracks || []);
    if (!currentTrack || currentTrack.id !== track.id) {
      originalQueue = makeQueueEntries(synchronizedQueue);
      currentQueueEntry = originalQueue[0];
      pendingQueue = originalQueue.slice(1);
      previousQueueEntries = [];
      playedQueueEntries = [currentQueueEntry];
      removedQueueEntries = [];
      notifyQueue();
      startTrack(track, false, syncState);
      return;
    }
    if (upcomingTracks) {
      originalQueue = makeQueueEntries(synchronizedQueue);
      currentQueueEntry = originalQueue[0];
      pendingQueue = originalQueue.slice(1);
      previousQueueEntries = [];
      playedQueueEntries = [currentQueueEntry];
      removedQueueEntries = [];
      notifyQueue();
    }
    updateSyncRef(targetPositionSeconds, Boolean(shouldPlay));
    var wasPlaying = loaded && !audio.paused;
    if (!shouldPlay) setPlayingState(false);
    // Parado, o a punto de reanudar, el salto no se oye: se coloca en el punto exacto antes de sonar.
    if ((!shouldPlay || !wasPlaying) && Math.abs(positionSeconds - targetPositionSeconds) > SYNC_PAUSED_TOLERANCE &&
        audio.duration) {
      trackHadSeek = true;
      seekAudio(clampToTrack(targetPositionSeconds));
    }
    if (shouldPlay) setPlayingState(true);
    followHost();
  }

  function stop() {
    if (mix) mix.cancel();
    saveListenTime();
    playbackGeneration += 1;
    syncRef = null;
    setSyncRate(1);
    audio.pause();
    audio.removeAttribute('src');
    audio.load();
    currentTrack = null;
    currentApi = null;
    synchronizedPlayback = null;
    recentTracks = [];
    loaded = false;
    scrobblePending = false;
    bar.hidden = true;
    setPlayButton(false);
    activeSeekBar = null;
    positionSeconds = 0;
    pendingQueue = [];
    currentQueueEntry = null;
    originalQueue = [];
    previousQueueEntries = [];
    playedQueueEntries = [];
    removedQueueEntries = [];
    updateTrackDisplay({});
    currentLyrics = null;
    lyricsStatus = 'empty';
    plainLyrics = '';
    lyricNodes = [];
    activeLyricIndex = -1;
    notifyPlayback();
    notifyLyrics();
    notifyQueue();
  }

  onAudio('timeupdate', function () {
    if (mix && loaded && currentTrack) {
      var ready = !playbackLocked && !synchronizedPlayback && repeat !== 'one' && pendingQueue.length;
      mix.tick(audio, currentTrack, ready ? pendingQueue[0].track : null, function (track) {
        return currentApi.streamUrl(track.id);
      });
    }
    if (loaded) updateProgress(audio.currentTime, audio.duration);
    followHost();
  });
  // Las teclas de medios del teclado pausan y reanudan el audio sin pasar por los botones.
  function syncPlayButton() {
    if (loaded) setPlayButton(!audio.paused);
  }
  onAudio('play', function () {
    // Dar a play tras acabar la última canción reanuda el mismo <audio> desde 0:00;
    // sin una pista nueva se reutilizaban el scrobble y el «now playing» ya enviados.
    if (trackFinished && currentTrack) {
      startTrack(currentTrack, fallbackUsed);
      return;
    }
    if (deferredStart && loaded) {
      deferredStart = false;
      startPlaybackClock(0);
      reportNowPlaying();
    }
    syncPlayButton();
  });
  onAudio('loadedmetadata', applySyncStart);
  if (root.addEventListener) root.addEventListener('pagehide', saveListenTime);
  onAudio('pause', function () {
    saveListenTime();
    if (syncRef) setSyncRate(1);
    syncPlayButton();
  });
  onAudio('ended', function () {
    maybeScrobble(audio.currentTime, audio.duration, true);
    finishTrack();
  });
  onAudio('error', function () {
    if (!currentTrack || !loaded) return;
    if (mix && mix.fallback()) { loadAudio(fallbackUsed); return; }
    var code = audio.error ? audio.error.code : 0;
    if (!fallbackUsed && (code === 3 || code === 4)) {
      fallbackUsed = true;
      setMessage('Formato no admitido directamente; probando transcodificación MP3…');
      loadAudio(true);
    } else {
      showPlaybackError(new Error('Error de audio ' + code));
    }
  });

  // Teclas «anterior» y «siguiente» del teclado; pausa y reproducir ya las atiende el audio.
  var mediaKeys = root.navigator && root.navigator.mediaSession;
  if (mediaKeys) {
    mediaKeys.setActionHandler('previoustrack', function () { previous(); });
    mediaKeys.setActionHandler('nexttrack', function () { next(true); });
  }

  playButton.addEventListener('click', toggle);
  fullPlayButton.addEventListener('click', toggle);
  document.addEventListener('keydown', function (event) {
    if ((event.code !== 'Space' && event.key !== ' ' && event.keyCode !== 32) ||
        event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    var target = event.target;
    if (target && (target.isContentEditable ||
        (typeof target.closest === 'function' &&
          target.closest('input, textarea, select, button, a[href], [role="button"], [contenteditable="true"]')))) {
      return;
    }
    if (!currentTrack || playbackLocked) return;
    event.preventDefault();
    if (!event.repeat) toggle();
  });
  previousButton.addEventListener('click', previous);
  document.getElementById('full-previous').addEventListener('click', previous);
  nextButton.addEventListener('click', function () { next(true); });
  document.getElementById('full-next').addEventListener('click', function () { next(true); });
  shuffleButton.addEventListener('click', function () { setShuffle(!shuffle); });
  repeatButton.addEventListener('click', cycleRepeat);
  queueButton.addEventListener('click', function () {
    document.getElementById('queue-panel').hidden = !document.getElementById('queue-panel').hidden;
    if (!document.getElementById('queue-panel').hidden) document.getElementById('queue-close').focus();
  });
  document.getElementById('queue-close').addEventListener('click', function () {
    document.getElementById('queue-panel').hidden = true;
    queueButton.focus();
  });
  fullPlayerButton.addEventListener('click', function () {
    document.getElementById('full-player').hidden = false;
    document.getElementById('full-player-close').focus();
  });
  document.getElementById('full-player-close').addEventListener('click', function () {
    document.getElementById('full-player').hidden = true;
    fullPlayerButton.focus();
  });
  bindSeekBar(seekBar);
  bindSeekBar(fullSeekBar);
  volumeSlider.addEventListener('input', function () { setVolume(volumeSlider.value); });
  // Tras usar el ratón se suelta el foco: si no, queda el aro del teclado alrededor.
  volumeSlider.addEventListener('pointerup', function () { if (volumeSlider.blur) volumeSlider.blur(); });
  // Rueda del ratón sobre el altavoz o la barra: 1 punto por muesca. Un panel táctil
  // manda muchos avances pequeños, que se suman hasta valer una muesca.
  var wheelTravel = 0;
  (volumeSlider.parentNode || volumeSlider).addEventListener('wheel', function (event) {
    if (!event.deltaY) return;
    event.preventDefault();
    var delta = event.deltaMode ? event.deltaY * 40 : event.deltaY;
    wheelTravel += delta;
    if (Math.abs(delta) < 90 && Math.abs(wheelTravel) < 100) return;
    setVolume(Math.round(volume * 100) + (wheelTravel < 0 ? 1 : -1));
    wheelTravel = 0;
  }, { passive: false });
  volumeButton.addEventListener('click', function () {
    setVolume(volume === 0 ? previousVolume * 100 : 0);
  });
  setVolume(volumeSlider.value);
  [artist, fullArtist].forEach(function (button) {
    button.addEventListener('click', function () {
      if (contextHandler && currentTrack && currentTrack.artistId) {
        contextHandler('artist', currentTrack.artistId, currentTrack.artist);
      }
    });
  });
  [album, fullAlbum].forEach(function (button) {
    button.addEventListener('click', function () {
      if (contextHandler && currentTrack && currentTrack.albumId) {
        contextHandler('album', currentTrack.albumId, currentTrack.album);
      }
    });
  });
  transcodeButton.addEventListener('click', function () {
    if (!currentTrack) return;
    fallbackUsed = true;
    setMessage('Solicitando transcodificación MP3…');
    loadAudio(true);
  });

  // Una revisión evita editar otra entrada si la cola cambió entre dos pulsaciones.
  function queuePreview(offset) {
    return pendingQueue.slice(offset, offset + 25).map(function (entry) {
      return {
        cover: String(entry.track.coverArt || entry.track.albumId || '').slice(0, 256),
        title: Array.from(String(entry.track.title || 'Sin título')).slice(0, 180).join(''),
        artist: Array.from(String(entry.track.artist || '')).slice(0, 120).join('')
      };
    });
  }

  function editQueue(edit, client) {
    if (playbackLocked || !client) return false;
    if (edit.kind === 'append' || edit.kind === 'prepend') {
      if (!edit.track || typeof edit.track.id !== 'string' || !edit.track.id) return false;
      if (!currentTrack) currentApi = client;
      if (edit.kind === 'append') addToQueue(publicTrack(edit.track));
      else insertNext(publicTrack(edit.track));
      return true;
    }
    var index = edit.index;
    if (edit.revision !== queueRevision || !Number.isInteger(index) || index < 0 || index >= pendingQueue.length) return false;
    if (edit.kind === 'remove') removeFromQueue(index);
    else if (edit.kind === 'jump') {
      if (!currentTrack) currentApi = client;
      moveInQueue(index, 0);
      next(true);
    } else if (edit.kind === 'move' && Number.isInteger(edit.to) && edit.to >= 0 && edit.to < pendingQueue.length) {
      moveInQueue(index, edit.to);
    } else return false;
    return true;
  }

  var connectRoute = null;

  function publicTrack(source) {
    var track = {};
    ['id', 'title', 'artist', 'artistId', 'album', 'albumId', 'coverArt', 'duration',
      'suffix', 'contentType', 'bitRate', 'year', 'genre', 'track', 'version'].forEach(function (field) {
      var value = source[field];
      if (typeof value === 'string' || typeof value === 'number') track[field] = value;
    });
    var artist = source.artists && source.artists[0];
    if (artist && typeof artist.name === 'string') track.artists = [{ name: artist.name }];
    return track;
  }

  // Índices compartidos para conservar duplicados, historial y orden al desactivar el aleatorio.
  function connectSnapshot() {
    if (!currentTrack || playbackLocked || !currentQueueEntry) return null;
    var entries = originalQueue.slice();
    var ids = new Map();
    entries.forEach(function (entry, i) { ids.set(entry.id, i); });
    function index(entry) {
      if (!ids.has(entry.id)) {
        ids.set(entry.id, entries.length);
        entries.push(entry);
      }
      return ids.get(entry.id);
    }
    var state = {
      original: originalQueue.length, current: index(currentQueueEntry),
      pending: pendingQueue.map(index), previous: previousQueueEntries.map(index),
      played: playedQueueEntries.map(index), removed: removedQueueEntries.map(index),
      shuffle: shuffle, repeat: repeat, event: listenEventId, active: activeSeconds,
      saved: savedSeconds, listened: listenedSeconds, scrobbled: scrobbled, started: trackStartedAt
    };
    state.tracks = entries.map(function (entry) { return publicTrack(entry.track); });
    return state;
  }

  function connectStart(state, api, position, waitForSource) {
    if (playbackLocked || !api || !state || !Array.isArray(state.tracks) || !state.event ||
        !Number.isInteger(state.original) || state.original < 0 || state.original > state.tracks.length ||
        state.tracks.some(function (track) { return !track || typeof track.id !== 'string' || !track.id; })) return false;
    var entries = makeQueueEntries(state.tracks);
    entries.slice(state.original).forEach(function (entry) { entry.sourceIndex = null; });
    function entryAt(i) {
      if (!Number.isInteger(i) || !entries[i]) throw new Error('Cola incompleta');
      return entries[i];
    }
    var current = entryAt(state.current);
    var lists = [state.pending, state.previous, state.played, state.removed].map(function (list) {
      return list.map(entryAt);
    });
    currentApi = api;
    currentQueueEntry = current;
    originalQueue = entries.slice(0, state.original);
    pendingQueue = lists[0];
    previousQueueEntries = lists[1];
    playedQueueEntries = lists[2];
    removedQueueEntries = lists[3];
    shuffle = Boolean(state.shuffle);
    repeat = state.repeat === 'all' || state.repeat === 'one' ? state.repeat : 'off';
    updateShuffleButton();
    paintRepeat();
    notifyQueue();
    var sync = { positionSeconds: position, isPlaying: true, createdAt: Date.now(), connect: state, waitForSource: waitForSource };
    startTrack(current.track, false, sync);
    syncRef = null;
    return true;
  }

  root.SonarisKVPlayer = {
    // Hasta recibir el último estado del origen, solo él envía el scrobble.
    connectFinish: function (event, source) {
      if (!connectWaiting || event !== listenEventId) return;
      connectWaiting = false;
      if (!source || source.event !== event || !currentTrack) return;
      activeSeconds = Math.max(activeSeconds, source.active);
      listenedSeconds = Math.max(listenedSeconds, source.listened);
      scrobbled = scrobbled || source.scrobbled;
      if (trackStartedAt) maybeScrobble(positionSeconds, getDuration(), false);
    },
    connectSnapshot: connectSnapshot,
    connectProgress: function () {
      return { active: activeSeconds, listened: listenedSeconds, scrobbled: scrobbled, pending: scrobblePending, audible: connectPlaying };
    },
    connectStart: connectStart,
    connectEvent: function () { return currentTrack ? listenEventId : null; },
    connectVolume: function () { return Math.round(volume * 100); },
    connectLevel: setVolume,
    connectMute: function (mute) { setVolume(mute ? 0 : (previousVolume || 0.5) * 100); },
    connectModes: function () { return { shuffle: shuffle, repeat: repeat, muted: Boolean(audio.muted) }; },
    setConnectRoute: function (handler) { connectRoute = handler; },
    connectTrack: publicTrack,
    queueState: function () { return { revision: queueRevision, count: pendingQueue.length }; },
    queuePreview: queuePreview,
    editQueue: editQueue,
    playHere: function (tracks, client, index, random) {
      if (random) playShuffledQueue(tracks, client, index);
      else playQueue(tracks, client, index);
    },
    play: function (track, client, compatibility) {
      if (!connectRoute || !connectRoute([track], 0, false)) play(track, client, compatibility);
    },
    playQueue: function (tracks, client, index, random) {
      if (!connectRoute || !connectRoute(tracks, index, random)) playQueue(tracks, client, index, random);
    },
    playShuffledQueue: function (tracks, client, index) {
      if (!connectRoute || !connectRoute(tracks, index, true)) playShuffledQueue(tracks, client, index);
    },
    addToQueue: addToQueue,
    insertNext: insertNext,
    removeFromQueue: removeFromQueue,
    moveInQueue: moveInQueue,
    setShuffle: setShuffle,
    cycleRepeat: cycleRepeat,
    setQueueListener: function (listener) { queueListener = listener; notifyQueue(); },
    // Avisa al pausar o reanudar, para que la lista muestre si la canción marcada suena o está en pausa.
    setPlayStateListener: function (listener) { playStateListener = listener; },
    setPlaybackListener: function (listener) { playbackListener = listener; notifyPlayback(); },
    setLyricsListener: function (listener) { lyricsListener = listener; notifyLyrics(); },
    getLyricsState: function () {
      return {
        track: currentTrack,
        lines: currentLyrics ? currentLyrics.lines : [],
        activeIndex: activeLyricIndex,
        plainLyrics: plainLyrics,
        status: lyricsStatus
      };
    },
    setContextHandler: function (handler) { contextHandler = handler; },
    getQueue: function () {
      var tracks = pendingQueue.map(function (entry) { return entry.track; });
      if (currentQueueEntry) {
        tracks.unshift(currentQueueEntry.track);
        return { tracks: tracks, index: 0 };
      }
      return { tracks: tracks, index: -1 };
    },
    getPlaybackState: function () {
      var isPlaying = loaded && !audio.paused && !audio.ended;
      return {
        isPlaying: isPlaying,
        positionSeconds: positionSeconds,
        durationSeconds: getDuration()
      };
    },
    setPlaybackLocked: setPlaybackLocked,
    setVolumePreferenceContext: setVolumePreferenceContext,
    setSynchronizedQueue: setSynchronizedQueue,
    setSynchronizedPlayback: setSynchronizedPlayback,
    isPlaybackLocked: function () { return playbackLocked; },
    getCurrentTrack: function () { return currentTrack; },
    next: function () { next(true); },
    previous: previous,
    toggle: toggle,
    seek: seek,
    seekToPosition: seekToPosition,
    stop: stop
  };
})(typeof globalThis !== 'undefined' ? globalThis : this);
