(function (root) {
  'use strict';

  var audio = document.createElement('audio');
  audio.preload = 'none';
  var bar = document.getElementById('player-bar');
  var title = document.getElementById('player-title');
  var artist = document.getElementById('player-artist');
  var message = document.getElementById('playback-message');
  var playButton = document.getElementById('play-toggle');
  var seekBar = document.getElementById('seek-bar');
  var timeLabel = document.getElementById('playback-time');
  var transcodeButton = document.getElementById('transcode-button');
  var nativePlayer = root.webapis && root.webapis.avplay ? root.webapis.avplay : null;
  var currentTrack = null;
  var currentApi = null;
  var backend = null;
  var fallbackUsed = false;
  var nativeAttempt = 0;
  var scrobbled = false;
  var scrobblePending = false;
  var nextScrobbleAttempt = 0;
  var trackStartedAt = 0;
  var playbackGeneration = 0;

  function setMessage(text) { message.textContent = text || ''; }

  function clock(seconds) {
    seconds = Math.max(0, Math.floor(seconds || 0));
    return Math.floor(seconds / 60) + ':' + ('0' + (seconds % 60)).slice(-2);
  }

  function updateProgress(position, duration) {
    position = Math.max(0, Number(position) || 0);
    duration = Math.max(0, Number(duration) || 0);
    seekBar.value = duration ? Math.round((position / duration) * 1000) : 0;
    timeLabel.textContent = clock(position) + ' / ' + clock(duration);
    maybeScrobble(position, duration, false);
  }

  function maybeScrobble(position, duration, completed) {
    if (!currentTrack || scrobbled || scrobblePending || Date.now() < nextScrobbleAttempt) return;
    if (!completed && !root.SubsonicApi.shouldScrobble(position, duration)) return;

    var trackId = currentTrack.id;
    var generation = playbackGeneration;
    scrobblePending = true;
    nextScrobbleAttempt = Date.now() + 30000;
    currentApi.scrobble(trackId, trackStartedAt || Date.now()).then(function () {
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

  function isUnsupported(error) {
    var text = error && error.message ? error.message : String(error || '');
    return /NOT_SUPPORTED|NotSupported|unsupported format|not supported/i.test(text);
  }

  function showPlaybackError(error) {
    var detail = error && error.message ? error.message : String(error || 'Error desconocido');
    setMessage('No se pudo reproducir: ' + detail);
    transcodeButton.hidden = fallbackUsed;
  }

  function closeNative() {
    if (!nativePlayer) return;
    var state = nativePlayer.getState();
    if (state === 'NONE') return;
    if (state !== 'IDLE') nativePlayer.stop();
    nativePlayer.close();
  }

  function startNative(compatibilityStream) {
    var track = currentTrack;
    var generation = playbackGeneration;
    var attempt = ++nativeAttempt;
    try {
      closeNative();
      backend = 'avplay';
      nativePlayer.setListener({
        oncurrentplaytime: function (milliseconds) {
          if (generation !== playbackGeneration || attempt !== nativeAttempt) return;
          updateProgress(milliseconds / 1000, nativePlayer.getDuration() / 1000);
        },
        onstreamcompleted: function () {
          if (generation !== playbackGeneration || attempt !== nativeAttempt) return;
          updateProgress(nativePlayer.getDuration() / 1000, nativePlayer.getDuration() / 1000);
          maybeScrobble(0, 0, true);
          playButton.textContent = '▶';
          setMessage('Reproducción finalizada');
        },
        onerror: function (errorId) { handleNativeFailure(errorId, generation, attempt); },
        onerrormsg: function (errorId, errorMessage) {
          handleNativeFailure(String(errorId) + ': ' + errorMessage, generation, attempt);
        },
        onbufferingstart: function () {
          if (generation === playbackGeneration && attempt === nativeAttempt) setMessage('Cargando audio…');
        },
        onbufferingcomplete: function () {
          if (generation === playbackGeneration && attempt === nativeAttempt) setMessage('');
        }
      });
      nativePlayer.open(currentApi.streamUrl(track.id, compatibilityStream ?
        { format: 'mp3', maxBitRate: 320 } : undefined));
      nativePlayer.prepareAsync(function () {
        if (generation !== playbackGeneration) return;
        nativePlayer.play();
        trackStartedAt = Date.now();
        playButton.textContent = 'Ⅱ';
        transcodeButton.hidden = true;
        setMessage(compatibilityStream ? 'Reproduciendo flujo MP3 compatible' : 'Reproduciendo flujo original');
      }, function (error) {
        handleNativeFailure(error, generation, attempt);
      });
    } catch (error) {
      handleNativeFailure(error, generation, attempt);
    }
  }

  function handleNativeFailure(error, generation, attempt) {
    if (generation !== playbackGeneration || attempt !== nativeAttempt) return;
    if (!fallbackUsed && isUnsupported(error)) {
      fallbackUsed = true;
      setMessage('Formato no admitido directamente; probando transcodificación MP3…');
      startNative(true);
      return;
    }
    showPlaybackError(error);
  }

  function startBrowser(compatibilityStream) {
    backend = 'html-audio';
    audio.src = currentApi.streamUrl(currentTrack.id, compatibilityStream ?
      { format: 'mp3', maxBitRate: 320 } : undefined);
    audio.play().then(function () {
      trackStartedAt = Date.now();
      playButton.textContent = 'Ⅱ';
      transcodeButton.hidden = true;
      setMessage(compatibilityStream ? 'Reproduciendo flujo MP3 compatible' : 'Reproduciendo flujo original');
    }).catch(showPlaybackError);
  }

  function play(track, api, compatibilityStream) {
    playbackGeneration += 1;
    currentTrack = track;
    currentApi = api;
    fallbackUsed = !!compatibilityStream;
    scrobbled = false;
    scrobblePending = false;
    nextScrobbleAttempt = 0;
    trackStartedAt = 0;
    bar.hidden = false;
    title.textContent = track.title || 'Canción sin título';
    artist.textContent = track.artist || track.album || '';
    seekBar.value = 0;
    timeLabel.textContent = '0:00 / ' + clock(track.duration);
    transcodeButton.hidden = true;
    setMessage('Preparando reproducción…');
    if (nativePlayer) startNative(fallbackUsed);
    else startBrowser(fallbackUsed);
  }

  function toggle() {
    if (!currentTrack) return;
    if (backend === 'avplay') {
      var state = nativePlayer.getState();
      if (state === 'PLAYING') {
        nativePlayer.pause();
        playButton.textContent = '▶';
      } else if (state === 'PAUSED' || state === 'READY') {
        nativePlayer.play();
        playButton.textContent = 'Ⅱ';
      }
    } else if (audio.paused) {
      audio.play().then(function () { playButton.textContent = 'Ⅱ'; }).catch(showPlaybackError);
    } else {
      audio.pause();
      playButton.textContent = '▶';
    }
  }

  function seek(value) {
    var fraction = Number(value) / 1000;
    if (backend === 'avplay') {
      var duration = nativePlayer.getDuration();
      if (duration > 0) nativePlayer.seekTo(Math.round(duration * fraction));
    } else if (audio.duration) {
      audio.currentTime = audio.duration * fraction;
    }
  }

  function stop() {
    playbackGeneration += 1;
    nativeAttempt += 1;
    if (nativePlayer && backend === 'avplay') {
      try {
        closeNative();
      } catch (error) {
        setMessage('No se pudo cerrar AVPlay: ' + (error.message || error));
      }
    }
    audio.pause();
    audio.removeAttribute('src');
    audio.load();
    currentTrack = null;
    currentApi = null;
    backend = null;
    scrobblePending = false;
    bar.hidden = true;
    playButton.textContent = '▶';
  }

  audio.addEventListener('timeupdate', function () {
    if (backend === 'html-audio') updateProgress(audio.currentTime, audio.duration);
  });
  audio.addEventListener('ended', function () {
    maybeScrobble(0, 0, true);
    playButton.textContent = '▶';
    setMessage('Reproducción finalizada');
  });
  audio.addEventListener('error', function () {
    if (!currentTrack || backend !== 'html-audio') return;
    var code = audio.error ? audio.error.code : 0;
    if (!fallbackUsed && (code === 3 || code === 4)) {
      fallbackUsed = true;
      setMessage('Formato no admitido directamente; probando transcodificación MP3…');
      startBrowser(true);
    } else {
      showPlaybackError(new Error('Error de audio ' + code));
    }
  });

  playButton.addEventListener('click', toggle);
  seekBar.addEventListener('change', function () { seek(seekBar.value); });
  transcodeButton.addEventListener('click', function () {
    if (!currentTrack) return;
    fallbackUsed = true;
    setMessage('Solicitando transcodificación MP3…');
    if (nativePlayer) startNative(true);
    else startBrowser(true);
  });

  root.SonarisKVPlayer = { play: play, toggle: toggle, seek: seek, stop: stop };
})(typeof globalThis !== 'undefined' ? globalThis : this);
