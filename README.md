# Sonaris-KV

Sonaris-KV is a Navidrome music client for Windows PCs, built for mouse and
keyboard. It uses the Subsonic/OpenSubsonic REST API.

## Current milestone

The app combines Navidrome browsing and playback with a responsive
desktop interface:

- Connects with Subsonic token authentication (`md5(password + salt)`).
- Loads artists, recent albums, genres in Discover, and playlists.
- Loads Navidrome's favorite songs and can add/remove songs using the
  Subsonic `star` and `unstar` endpoints.
- Opens on a Home screen with real Navidrome recently played albums (the
  Subsonic `getAlbumList2(recent)` type),
  the signed-in user's own playlists, newest-added albums, artists, favorites, and popular items. The
  highlighted album carousel advances every 3.5 seconds and can be changed
  with its thumbnail controls. The newest album row follows Navidrome's
  `getAlbumList2(newest)` order. Recently
  started songs and Continue Listening reflect the current app session.
- Adds real Home shortcuts for the current track, saved favorites, playlists,
  and the discovery screen.
- Uses a separate Discover view: randomized albums from Navidrome
  (`getAlbumList2(random)`), random songs (`getRandomSongs`), randomly selected
  library artists, and genre links. It does not show recently played or
  frequently played items; those stay in their own Home sections.
- Adds Sonaris Listen, a self-hosted listening history with authenticated,
  per-user scrobbles, real period statistics, and annual Wrapped data.
- Opens albums and searches the library.
- Shows artist images only when supplied by Navidrome or its artist metadata,
  with every release returned by `getArtist(id)` rendered as a navigable
  discography.
- Provides playlist details, album artwork, track ordering, duration totals,
  and server-synchronized playlist creation, name/description edits, track
  additions/removals, and deletion.
- Reorders the queue by dragging a song by its cover or name.
- Reorders your own playlists by dragging a song up or down with the mouse; the
  new order is saved in Navidrome.
- Keeps a persistent player with previous/next, shuffle that restores playlist
  order when disabled, separate playlist/song repeat modes, volume, seek, album
  and playlist playback, plus a locally managed, reorderable queue. Volume
  starts at 50% and is saved locally per Navidrome server and user. Space
  toggles playback when focus is outside interactive controls.
- Opens the Now Playing section by selecting the player-bar cover or song title,
  keeps successful stream status messages out of the player area, and shows
  small cover artwork alongside each queued song and artist.
- Adds Ritmo shared listening: a host streams the room's queue, guests follow
  playback and can request tracks for host approval or add them directly when
  the host switches the room to open-queue mode. Repeated requests for the same
  song are tracked separately; concurrent double submissions are blocked.
  Accepted/open-queue tracks are inserted immediately after the current track
  without interrupting playback.
  Ritmo shows current and pending track artwork and keeps participant queues
  synchronized. Rooms are kept on Sonaris Listen (no Navidrome playlists), so
  everyone needs it connected, with a distinct account on the same Navidrome
  server. Invitations have pending, accepted and rejected states.
- Adds a Social section stored on Sonaris Listen (no Navidrome playlists):
  a nickname nobody else can use, friend requests, presence and the song a
  friend is playing, visible only to friends. Social needs Sonaris Listen; music
  keeps working without it. Ritmo hosts can invite added friends directly.
- Refreshes the desktop presentation of Ritmo and Social with clear room,
  participant, invitation, friendship, request, and listening states, while
  preserving their existing interaction flows.
- Shows public playlists from other users in the community subsection for all
  users, and private playlists there for confirmed Navidrome administrators.
  Application-internal playlists are excluded, and community playlists remain
  read-only.
- Navigates to album and artist pages from track metadata and player context
  controls when Navidrome supplies the corresponding IDs.
- Loads lyrics automatically from LRCLIB, falling back to Navidrome; prefers timed LRC,
  synchronizes lines to playback, and caches results locally. Album credits
  stored as lyrics are ignored. Track title, artist, album and duration are
  sent to LRCLIB; Navidrome credentials are never sent to it. As a last resort
  it asks Netease, through a `/sonaris-letras/buscar` route on your own server
  (optional; without it Netease is skipped).
- Offers recently played and frequently played albums when the corresponding
  Subsonic endpoints are available.
- Keeps cover-art addresses stable during a session so the browser cache is
  reused, and shares identical Navidrome reads that are in flight at once.
- Keeps browser scrollbars slim and hides horizontal tracks except for a
  miniature section-navigation scrollbar; rows of albums, artists, and
  playlists show left/right buttons only when contents extend beyond view.
- Separates track titles, artist links, and album links into aligned metadata
  positions.
- Replaces login welcome copy with a random, cross-fading gallery of three
  circular images at a time. Navidrome artwork is added after authentication;
  include local images to show artwork before sign-in. The optional remembered
  login saves only the Navidrome server URL and username.
- Lets you include your own pre-login gallery images in
  [`assets/login-gallery/`](./assets/login-gallery/README.md); run
  `npm run gallery:sync` after copying photos.
- Uses a persistent left navigation rail, wide artwork-led content rows, and a
  high-contrast focus state.
- Keeps the visual hierarchy consistent across the library, detail pages,
  playlists, queue, lyrics, connection screen, and persistent player.
- Plays the original stream with HTML audio.
- Retries the server stream as MP3 when the player reports an unsupported
  format; this is a compatibility fallback and is lossy.
- Reports now-playing to Navidrome when playback starts and submits the
  listening history after the Subsonic playback threshold is reached. Sonaris
  Listen separately counts active audio advancement (excluding pause/seek),
  stores qualified events in a persistent local outbox, and syncs them to its
  own API.
- Keeps Navidrome credentials in memory unless "Guardar credenciales" is on.
  The Windows app then also stores the password, encrypted with Electron
  `safeStorage` (tied to the Windows user), and signs in automatically on
  start. In a browser only the server URL and username are stored.
- Uses the tested Subsonic scrobble threshold
  (`min(50% of track duration, 4 minutes)`).

## Run locally

From the extracted project directory, start a local web server:

```sh
python3 -m http.server 8000
```

On Windows, `py -m http.server 8000` may be used instead. Then open
`http://localhost:8000` in a browser and connect to your Navidrome URL, for
example `https://music.example.com`. For development on a local network, HTTP
may be used, but credentials and library traffic are not encrypted; use HTTPS
for normal use. In the browser the remembered-login setting stores only the
server URL and username; the Navidrome password is not persisted.

The Navidrome server must allow requests from the app's origin (CORS).

## Sonaris Listen API

The independent Python/SQLite service uses only the standard library. On Termux
one installer sets it up, and `sonaris-listen pair` prints the address and the
one-time code to type in the app's Listen section. Installation, API reference,
backup/restore, and Docker instructions are in
[`listen-server/README.md`](./listen-server/README.md). The API stores only
hashes of tokens and codes and never receives Navidrome passwords.

## Windows desktop app

To build the x64
installer, install Node.js, open a terminal in the project directory, and
run:

```sh
npm install
npm run package:windows
```

The installer is created at `releases/Sonaris-KV-2.3.14-Instalador.exe`. Run it
once on the Windows PC: it installs for the current user and adds Desktop and
Start menu shortcuts, so later launches start without unpacking anything. It
does not require a separate browser or Node.js installation. The app starts a local-only web server on
`http://127.0.0.1:38765`, so allow that origin in Navidrome's CORS settings if
the server rejects desktop connections. The port must be available. Windows may show a SmartScreen warning because the executable is
not code-signed. The prebuilt installer is available from the
[GitHub Releases page](https://github.com/korvilash/SONARIS-KV/releases/latest).

Social needs a Sonaris Listen server. Sonaris looks for it automatically at
`<your Navidrome address>/listen` (or port 8765 on a local network); you can also
connect it from the Listen tab. Choose a nick once: it cannot be repeated,
ignoring case, accents and spaces. Connecting also records your listens in
Listen. Profiles and friendships from older versions are moved automatically
and the old playlist is deleted; a friendship is restored once both people have
updated.

To use Ritmo, open its section and create a room. You can still enter an
eight-character code / Sonaris-KV invitation, or invite an existing friend
directly from the host room; the invited friend accepts from their Ritmo
section, where they can also reject it. Sent invitations show whether they are
pending, accepted, or rejected. Inside a room anyone can search songs (guests
request them), see what plays next, and the host can expel a guest. Ritmo needs
Sonaris Listen: a room closes when its host leaves, after five minutes without
the host, or if Listen restarts.

## Technical reference

[Subsonic API](https://www.subsonic.org/pages/api.jsp#getAlbumList2) and
[Navidrome's album-list implementation](https://github.com/navidrome/navidrome/blob/master/server/subsonic/album_lists.go).

The Samsung TV (Tizen) build was discontinued; commit `6d14f38` is the last one
that includes its packaging.
