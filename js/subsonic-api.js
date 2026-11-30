(function (root) {
  'use strict';

  var API_VERSION = '1.16.1';

  function md5(input) {
    function add(x, y) { return (x + y) | 0; }
    function rotate(x, c) { return (x << c) | (x >>> (32 - c)); }
    function wordHex(value) {
      var hex = '';
      for (var i = 0; i < 4; i++) {
        hex += ('0' + ((value >>> (i * 8)) & 255).toString(16)).slice(-2);
      }
      return hex;
    }

    var bytes = unescape(encodeURIComponent(input));
    var length = bytes.length;
    var words = [];
    for (var i = 0; i < length; i++) {
      words[i >> 2] = (words[i >> 2] || 0) | (bytes.charCodeAt(i) << ((i % 4) * 8));
    }
    words[length >> 2] = (words[length >> 2] || 0) | (0x80 << ((length % 4) * 8));
    words[(((length + 8) >>> 6) << 4) + 14] = length * 8;

    var shifts = [
      7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22,
      5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20,
      4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23,
      6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21
    ];
    var constants = [];
    for (var k = 0; k < 64; k++) constants[k] = Math.floor(Math.abs(Math.sin(k + 1)) * 4294967296) | 0;
    var a0 = 0x67452301 | 0;
    var b0 = 0xefcdab89 | 0;
    var c0 = 0x98badcfe | 0;
    var d0 = 0x10325476 | 0;

    for (var offset = 0; offset < words.length; offset += 16) {
      var a = a0, b = b0, c = c0, d = d0;
      for (var j = 0; j < 64; j++) {
        var f, g;
        if (j < 16) { f = (b & c) | (~b & d); g = j; }
        else if (j < 32) { f = (d & b) | (~d & c); g = (5 * j + 1) % 16; }
        else if (j < 48) { f = b ^ c ^ d; g = (3 * j + 5) % 16; }
        else { f = c ^ (b | ~d); g = (7 * j) % 16; }
        var next = add(a, add(add(f, constants[j]), words[offset + g] || 0));
        var previousD = d;
        d = c;
        c = b;
        b = add(b, rotate(next, shifts[j]));
        a = previousD;
      }
      a0 = add(a0, a);
      b0 = add(b0, b);
      c0 = add(c0, c);
      d0 = add(d0, d);
    }
    return wordHex(a0) + wordHex(b0) + wordHex(c0) + wordHex(d0);
  }

  function SubsonicApi(options) {
    this.serverUrl = options.serverUrl.replace(/\/+$/, '');
    this.username = options.username;
    this.password = options.password;
    this.fetch = options.fetch || root.fetch.bind(root);
    this.makeSalt = options.makeSalt || function () {
      var values = new Uint8Array(12);
      root.crypto.getRandomValues(values);
      return Array.prototype.map.call(values, function (value) {
        return ('0' + value.toString(16)).slice(-2);
      }).join('');
    };
  }

  SubsonicApi.prototype.request = function (method, params) {
    var salt = this.makeSalt();
    var query = new URLSearchParams({
      u: this.username,
      t: md5(this.password + salt),
      s: salt,
      v: API_VERSION,
      c: 'Sonaris-KV',
      f: 'json'
    });
    Object.keys(params || {}).forEach(function (key) {
      if (params[key] !== undefined && params[key] !== null) query.set(key, params[key]);
    });

    return this.fetch(this.serverUrl + '/rest/' + method + '.view?' + query.toString())
      .then(function (response) {
        if (!response.ok) throw new Error('El servidor respondió con HTTP ' + response.status);
        return response.json();
      })
      .then(function (payload) {
        var result = payload && payload['subsonic-response'];
        if (!result) throw new Error('Respuesta no válida de la API Subsonic');
        if (result.status !== 'ok') {
          var apiError = result.error || {};
          throw new Error(apiError.message || 'Navidrome rechazó la solicitud');
        }
        return result;
      });
  };

  SubsonicApi.prototype.ping = function () { return this.request('ping'); };
  SubsonicApi.prototype.getArtists = function () { return this.request('getArtists').then(function (r) { return (r.artists || {}).index || []; }); };
  SubsonicApi.prototype.getAlbums = function () {
    return this.request('getAlbumList2', { type: 'newest', size: 48 }).then(function (r) { return (r.albumList2 || {}).album || []; });
  };
  SubsonicApi.prototype.getGenres = function () { return this.request('getGenres').then(function (r) { return (r.genres || {}).genre || []; }); };
  SubsonicApi.prototype.getPlaylists = function () { return this.request('getPlaylists').then(function (r) { return (r.playlists || {}).playlist || []; }); };
  SubsonicApi.prototype.getStarred = function () {
    return this.request('getStarred').then(function (r) {
      return r.starred || { song: [], album: [], artist: [] };
    });
  };
  SubsonicApi.prototype.getAlbum = function (id) { return this.request('getAlbum', { id: id }).then(function (r) { return r.album || { song: [] }; }); };
  SubsonicApi.prototype.getArtist = function (id) { return this.request('getArtist', { id: id }).then(function (r) { return r.artist || { album: [] }; }); };
  SubsonicApi.prototype.getPlaylist = function (id) { return this.request('getPlaylist', { id: id }).then(function (r) { return r.playlist || { entry: [] }; }); };
  SubsonicApi.prototype.setStarred = function (id, starred) {
    return this.request(starred ? 'star' : 'unstar', { id: id });
  };
  SubsonicApi.prototype.search = function (query) {
    return this.request('search3', { query: query, songCount: 40, albumCount: 24, artistCount: 24 })
      .then(function (r) { return r.searchResult3 || {}; });
  };
  SubsonicApi.prototype.scrobble = function (id, timestamp) {
    return this.request('scrobble', {
      id: id,
      submission: 'true',
      time: timestamp || Date.now()
    });
  };
  SubsonicApi.prototype.streamUrl = function (id, options) {
    var salt = this.makeSalt();
    var params = new URLSearchParams({
      u: this.username,
      t: md5(this.password + salt),
      s: salt,
      v: API_VERSION,
      c: 'Sonaris-KV',
      id: id
    });
    Object.keys(options || {}).forEach(function (key) {
      if (options[key] !== undefined && options[key] !== null) params.set(key, options[key]);
    });
    return this.serverUrl + '/rest/stream.view?' + params.toString();
  };
  SubsonicApi.prototype.coverUrl = function (id, size) {
    var salt = this.makeSalt();
    var params = new URLSearchParams({
      u: this.username,
      t: md5(this.password + salt),
      s: salt,
      v: API_VERSION,
      c: 'Sonaris-KV',
      id: id,
      size: size || 500
    });
    return this.serverUrl + '/rest/getCoverArt.view?' + params.toString();
  };

  SubsonicApi.shouldScrobble = function (positionSeconds, durationSeconds) {
    if (!Number.isFinite(positionSeconds) || !Number.isFinite(durationSeconds) || durationSeconds <= 0) return false;
    return positionSeconds >= Math.min(durationSeconds / 2, 240);
  };
  SubsonicApi.md5 = md5;

  root.SubsonicApi = SubsonicApi;
  if (typeof module !== 'undefined' && module.exports) module.exports = SubsonicApi;
})(typeof globalThis !== 'undefined' ? globalThis : this);
