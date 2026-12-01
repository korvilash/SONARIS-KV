(function (root) {
  'use strict';

  var audio = document.createElement('audio');
  audio.preload = 'none';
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
  var lyricsContent = document.getElementById('lyrics-content');
  var transcodeButton = document.getElementById('transcode-button');
  var lyricsService = root.SonarisKVLyrics ? root.SonarisKVLyrics.create() : null;
  var nativePlayer = root.webapis && root.webapis.avplay ? root.webapis.avplay : null;
  var currentTrack = null;
  var queue = [];
  var queueIndex = -1;
  var shuffle = false;
  var repeat = 'off';
  var playbackLocked = false;
  var synchronizedPlayback = null;
  var positionSeconds = 0;
  var queueListener = null;
  var playbackListener = null;
  var lyricsListener = null;
  var contextHandler = null;
  var recentTracks = [];
  var currentApi = null;
  var backend = null;
  var fallbackUsed = false;
  var nativeAttempt = 0;
  var nowPlayingSent = false;
  var scrobbled = false;
  var scrobblePending = false;
  var nextScrobbleAttempt = 0;
  var trackStartedAt = 0;
  var playbackGeneration = 0;
  var currentLyrics = null;
  var lyricsStatus = 'empty';
  var plainLyrics = '';
  var lyricNodes = [];
  var activeLyricIndex = -1;

  function setMessage(text) { message.textContent = text || ''; }
  function setPlayButton(text) {
    playButton.textContent = text;
    fullPlayButton.textContent = text;
  }

  function setCoverImage(image, id, size) {
    image._coverGeneration = (image._coverGeneration || 0) + 1;
    var generation = image._coverGeneration;
    var refreshed = false;
    image.hidden = false;
    image.classList.remove('cover-fallback');
    image.onload = function () {
      if (generation === image._coverGeneration) image.classList.remove('cover-fallback');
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
    duration = Math.max(0, Number(duration) || 0);
    positionSeconds = position;
    seekBar.value = duration ? Math.round((position / duration) * 1000) : 0;
    fullSeekBar.value = seekBar.value;
    elapsedLabel.textContent = clock(position);
    document.getElementById('full-elapsed').textContent = clock(position);
    document.getElementById('full-duration').textContent = clock(duration);
    timeLabel.textContent = clock(position) + ' / ' + clock(duration);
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
    if (!currentTrack || scrobbled || scrobblePending || Date.now() < nextScrobbleAttempt) return;
    if (!completed && !root.SubsonicApi.shouldScrobble(position, duration)) return;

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

  function reportNowPlaying() {
    if (!currentTrack || !currentApi || nowPlayingSent) return;
    nowPlayingSent = true;
    var generation = playbackGeneration;
    currentApi.scrobble(currentTrack.id, trackStartedAt || Date.now(), false).catch(function (error) {
      if (generation !== playbackGeneration) return;
      setMessage('Navidrome no pudo actualizar la reproducción: ' + error.message);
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
          finishTrack();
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
        if (synchronizedPlayback) {
          if (synchronizedPlayback.positionSeconds > 0) {
            nativePlayer.seekTo(Math.round(synchronizedPlayback.positionSeconds * 1000));
          }
          if (!synchronizedPlayback.isPlaying) nativePlayer.pause();
        }
        trackStartedAt = Date.now();
        reportNowPlaying();
        setPlayButton(synchronizedPlayback && !synchronizedPlayback.isPlaying ? '▶' : 'Ⅱ');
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
      if (synchronizedPlayback) {
        if (synchronizedPlayback.positionSeconds > 0) {
          audio.currentTime = synchronizedPlayback.positionSeconds;
        }
        if (!synchronizedPlayback.isPlaying) audio.pause();
      }
      trackStartedAt = Date.now();
      reportNowPlaying();
      setPlayButton(synchronizedPlayback && !synchronizedPlayback.isPlaying ? '▶' : 'Ⅱ');
      transcodeButton.hidden = true;
      setMessage(compatibilityStream ? 'Reproduciendo flujo MP3 compatible' : 'Reproduciendo flujo original');
    }).catch(showPlaybackError);
  }

  function updateTrackDisplay(track) {
    title.textContent = track.title || 'Canción sin título';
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

  function notifyQueue() {
    if (queueListener) queueListener(queue.slice(), queueIndex);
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

  function startTrack(track, compatibilityStream, syncState) {
    playbackGeneration += 1;
    currentTrack = track;
    fallbackUsed = !!compatibilityStream;
    synchronizedPlayback = syncState || null;
    nowPlayingSent = false;
    scrobbled = false;
    scrobblePending = false;
    nextScrobbleAttempt = 0;
    trackStartedAt = 0;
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
    timeLabel.textContent = '0:00 / ' + clock(track.duration);
    elapsedLabel.textContent = '0:00';
    document.getElementById('full-elapsed').textContent = '0:00';
    document.getElementById('full-duration').textContent = clock(track.duration);
    transcodeButton.hidden = true;
    setMessage('Preparando reproducción…');
    if (nativePlayer) startNative(fallbackUsed);
    else startBrowser(fallbackUsed);
  }

  function play(track, api, compatibilityStream) {
    if (playbackLocked) return;
    currentApi = api;
    queue = [track];
    queueIndex = 0;
    notifyQueue();
    startTrack(track, compatibilityStream);
  }

  function playQueue(tracks, api, startIndex) {
    if (playbackLocked) return;
    currentApi = api;
    queue = (tracks || []).slice();
    queueIndex = Math.max(0, Math.min(Number(startIndex) || 0, queue.length - 1));
    if (!queue.length) {
      notifyQueue();
      return;
    }
    notifyQueue();
    startTrack(queue[queueIndex]);
  }

  function next(manual) {
    if (playbackLocked) return;
    if (!queue.length) return;
    if (repeat === 'one' && !manual && currentTrack) {
      startTrack(currentTrack);
      return;
    }
    var nextIndex;
    if (queueIndex + 1 < queue.length) {
      nextIndex = queueIndex + 1;
    } else if (repeat === 'all') {
      nextIndex = 0;
    } else {
      setPlayButton('▶');
      setMessage('Reproducción finalizada');
      return;
    }
    queueIndex = nextIndex;
    notifyQueue();
    startTrack(queue[queueIndex]);
  }

  function previous() {
    if (playbackLocked) return;
    if (!queue.length) return;
    if (positionSeconds > 3) {
      seek(0);
      return;
    }
    if (queueIndex > 0) {
      queueIndex -= 1;
    } else if (repeat === 'all' && queue.length) {
      queueIndex = queue.length - 1;
    } else {
      seek(0);
      return;
    }
    notifyQueue();
    startTrack(queue[queueIndex]);
  }

  function finishTrack() {
    if (repeat === 'one') {
      startTrack(currentTrack);
      return;
    }
    if (queueIndex + 1 < queue.length || repeat === 'all') {
      next(false);
      return;
    }
    setPlayButton('▶');
    setMessage('Reproducción finalizada');
  }

  function continueCurrent() {
    if (!currentTrack) {
      if (recentTracks.length && currentApi) play(recentTracks[0], currentApi);
      return;
    }
    if (positionSeconds >= Math.max(0, Number(currentTrack.duration) - 1)) {
      startTrack(currentTrack);
      return;
    }
    if (backend === 'avplay') {
      var state = nativePlayer.getState();
      if (state === 'PAUSED' || state === 'READY') toggle();
    } else if (audio.ended) {
      startTrack(currentTrack);
    } else if (audio.paused) {
      toggle();
    }
  }

  function addToQueue(track) {
    if (playbackLocked) return;
    queue.push(track);
    notifyQueue();
  }

  function removeFromQueue(index) {
    if (playbackLocked) return;
    if (index < 0 || index >= queue.length) return;
    queue.splice(index, 1);
    if (index < queueIndex) queueIndex -= 1;
    else if (index === queueIndex) {
      if (!queue.length) {
        stop();
        return;
      }
      queueIndex = Math.min(index, queue.length - 1);
      startTrack(queue[queueIndex]);
    }
    notifyQueue();
  }

  function moveInQueue(from, to) {
    if (playbackLocked) return;
    if (from < 0 || from >= queue.length || to < 0 || to >= queue.length || from === to) return;
    var moved = queue.splice(from, 1)[0];
    queue.splice(to, 0, moved);
    if (from === queueIndex) queueIndex = to;
    else if (from < queueIndex && to >= queueIndex) queueIndex -= 1;
    else if (from > queueIndex && to <= queueIndex) queueIndex += 1;
    notifyQueue();
  }

  function setShuffle(enabled) {
    if (playbackLocked) return;
    shuffle = Boolean(enabled);
    if (shuffle && queueIndex >= 0) {
      var upcoming = queue.slice(queueIndex + 1);
      for (var i = upcoming.length - 1; i > 0; i--) {
        var randomIndex = Math.floor(Math.random() * (i + 1));
        var value = upcoming[i];
        upcoming[i] = upcoming[randomIndex];
        upcoming[randomIndex] = value;
      }
      queue = queue.slice(0, queueIndex + 1).concat(upcoming);
      notifyQueue();
    }
    shuffleButton.classList.toggle('is-active', shuffle);
    shuffleButton.setAttribute('aria-pressed', String(shuffle));
  }

  function cycleRepeat() {
    if (playbackLocked) return;
    repeat = repeat === 'off' ? 'all' : repeat === 'all' ? 'one' : 'off';
    repeatButton.textContent = repeat === 'one' ? '↻¹' : '↻';
    repeatButton.classList.toggle('is-active', repeat !== 'off');
    repeatButton.setAttribute('aria-label', repeat === 'one' ? 'Repetir canción' :
      repeat === 'all' ? 'Repetir cola' : 'Sin repetición');
  }

  function toggle() {
    if (playbackLocked) return;
    if (!currentTrack) return;
    if (backend === 'avplay') {
      var state = nativePlayer.getState();
      if (state === 'PLAYING') {
        nativePlayer.pause();
        setPlayButton('▶');
      } else if (state === 'PAUSED' || state === 'READY') {
        nativePlayer.play();
        setPlayButton('Ⅱ');
      }
    } else if (audio.paused) {
      audio.play().then(function () { setPlayButton('Ⅱ'); }).catch(showPlaybackError);
    } else {
      audio.pause();
      setPlayButton('▶');
    }
  }

  function seek(value) {
    if (playbackLocked) return;
    var fraction = Number(value) / 1000;
    if (backend === 'avplay') {
      var duration = nativePlayer.getDuration();
      if (duration > 0) nativePlayer.seekTo(Math.round(duration * fraction));
    } else if (audio.duration) {
      audio.currentTime = audio.duration * fraction;
    }
  }

  function setPlaybackLocked(locked) {
    playbackLocked = Boolean(locked);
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
    if (backend === 'avplay') {
      var state = nativePlayer.getState();
      if (shouldPlay && (state === 'PAUSED' || state === 'READY')) nativePlayer.play();
      else if (!shouldPlay && state === 'PLAYING') nativePlayer.pause();
    } else if (backend === 'html-audio') {
      if (shouldPlay && audio.paused) audio.play().catch(showPlaybackError);
      else if (!shouldPlay && !audio.paused) audio.pause();
    }
    setPlayButton(shouldPlay ? 'Ⅱ' : '▶');
  }

  function setSynchronizedPlayback(track, api, targetPositionSeconds, shouldPlay) {
    if (!track || !track.id) return;
    targetPositionSeconds = Math.max(0, Number(targetPositionSeconds) || 0);
    currentApi = api;
    var syncState = {
      positionSeconds: targetPositionSeconds,
      isPlaying: Boolean(shouldPlay)
    };
    if (!currentTrack || currentTrack.id !== track.id) {
      queue = [track];
      queueIndex = 0;
      notifyQueue();
      startTrack(track, false, syncState);
      return;
    }
    if (Math.abs(positionSeconds - targetPositionSeconds) > 2) {
      if (backend === 'avplay') {
        var duration = nativePlayer.getDuration();
        if (duration > 0) {
          nativePlayer.seekTo(Math.min(Math.round(targetPositionSeconds * 1000), duration - 1000));
        }
      } else if (audio.duration) {
        audio.currentTime = Math.min(targetPositionSeconds, Math.max(0, audio.duration - 1));
      }
    }
    setPlayingState(Boolean(shouldPlay));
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
    synchronizedPlayback = null;
    recentTracks = [];
    backend = null;
    scrobblePending = false;
    bar.hidden = true;
    setPlayButton('▶');
    positionSeconds = 0;
    queue = [];
    queueIndex = -1;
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

  audio.addEventListener('timeupdate', function () {
    if (backend === 'html-audio') updateProgress(audio.currentTime, audio.duration);
  });
  audio.addEventListener('ended', function () {
    maybeScrobble(0, 0, true);
    finishTrack();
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
  fullPlayButton.addEventListener('click', toggle);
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
  seekBar.addEventListener('change', function () { seek(seekBar.value); });
  fullSeekBar.addEventListener('change', function () { seek(fullSeekBar.value); });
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
    if (nativePlayer) startNative(true);
    else startBrowser(true);
  });

  root.SonarisKVPlayer = {
    play: play,
    playQueue: playQueue,
    addToQueue: addToQueue,
    removeFromQueue: removeFromQueue,
    moveInQueue: moveInQueue,
    setShuffle: setShuffle,
    cycleRepeat: cycleRepeat,
    continueCurrent: continueCurrent,
    getRecentTracks: function () { return recentTracks.slice(); },
    setQueueListener: function (listener) { queueListener = listener; notifyQueue(); },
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
    getQueue: function () { return { tracks: queue.slice(), index: queueIndex }; },
    getPlaybackState: function () {
      var isPlaying = false;
      if (backend === 'avplay' && nativePlayer) {
        isPlaying = nativePlayer.getState() === 'PLAYING';
      } else if (backend === 'html-audio') {
        isPlaying = !audio.paused && !audio.ended;
      }
      return { isPlaying: isPlaying, positionSeconds: positionSeconds };
    },
    setPlaybackLocked: setPlaybackLocked,
    setSynchronizedPlayback: setSynchronizedPlayback,
    isPlaybackLocked: function () { return playbackLocked; },
    getCurrentTrack: function () { return currentTrack; },
    next: function () { next(true); },
    previous: previous,
    toggle: toggle,
    seek: seek,
    stop: stop
  };
})(typeof globalThis !== 'undefined' ? globalThis : this);
