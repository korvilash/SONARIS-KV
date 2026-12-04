# Sonaris-KV

Sonaris-KV is a Navidrome music client with a desktop-first PC interface and a
Samsung Tizen build. It uses the Subsonic/OpenSubsonic REST API; current visual
work prioritizes desktop mouse and keyboard use while retaining the existing
Tizen support.

## Current milestone

The app combines Navidrome browsing and playback with a responsive,
desktop-first interface:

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
  synchronized. Ritmo uses a Sonaris-KV
  protocol and invitation format of its own, using Navidrome as its transport
  without requiring an additional coordination server. Everyone must use a
  distinct account on the same Navidrome server. Ritmo creates temporary
  public playlists containing room state and presence; other Navidrome users
  can see them while the room is active, and Sonaris hides these technical
  playlists from its library. Sent and received invitations have separate
  pending, accepted, and rejected states. Each participant removes the
  temporary playlists owned by their account when leaving; the room owner
  removes the room state, and expired session data is swept after missed
  heartbeats.
- Requires a one-time Sonaris-KV nickname after the first Navidrome login and
  adds a Social section to find profiles on that same server, send/accept friend
  requests, and see friends' listening status while they are connected. Users
  can change their nickname in Social. Social profiles and listening status
  use public Navidrome playlists, so their metadata may be visible to users of
  that server. These persistent profile playlists store friendship and request
  data and are kept separate from Ritmo's temporary room playlists. Ritmo hosts
  can invite added friends directly, and recipients can accept invitations in
  Ritmo without entering a room code.
- Refreshes the desktop presentation of Ritmo and Social with clear room,
  participant, invitation, friendship, request, and listening states, while
  preserving their existing interaction flows.
- Shows public playlists from other users in the community subsection for all
  users, and private playlists there for confirmed Navidrome administrators.
  Application-internal playlists are excluded, and community playlists remain
  read-only.
- Navigates to album and artist pages from track metadata and player context
  controls when Navidrome supplies the corresponding IDs.
- Loads lyrics automatically in priority order from Navidrome, LRCLIB, then
  Netease Cloud Music; prefers timed LRC, synchronizes lines to playback, and
  caches results locally. External lyrics lookup needs network access and a
  browser-compatible CORS response from the provider. Track title and artist
  are sent to the public lyrics services; Navidrome credentials are never sent
  to them. Netease search uses a CORS reader relay because its search endpoint
  does not allow browser cross-origin requests.
- Offers recently played and frequently played albums when the corresponding
  Subsonic endpoints are available. `getTopSongs` is only queried with a
  non-empty artist, as required by Navidrome.
- Uses large focus targets and directional remote-key navigation.
- Keeps browser scrollbars slim and hides horizontal tracks except for a
  miniature section-navigation scrollbar; rows of albums, artists, and
  playlists show left/right buttons only when contents extend beyond view.
- Detects Samsung Tizen at runtime, keeps focus outlines visible with the TV
  remote, provides spacing and artwork-ratio fallbacks for older TV web engines,
  and reduces decorative blur/animation work on the television.
- Separates track titles, artist links, and album links into aligned metadata
  positions while keeping the existing remote navigation and link behavior.
- Replaces login welcome copy with a random, cross-fading gallery of three
  circular images at a time. Navidrome artwork is added after authentication;
  include local images to show artwork before sign-in. The optional remembered
  login saves only the Navidrome server URL and username.
- Lets you include your own pre-login gallery images in
  [`assets/login-gallery/`](./assets/login-gallery/README.md); run
  `npm run gallery:sync` after copying photos, or let WGT packaging sync them
  automatically.
- Uses a persistent left navigation rail, wide artwork-led content rows, and a
  high-contrast focus state sized for remote control from the sofa.
- Keeps the visual hierarchy consistent across the library, detail pages,
  playlists, queue, lyrics, connection screen, and persistent player.
- Plays the original stream through Samsung AVPlay when the Tizen API is
  present, or HTML audio during browser development.
- Retries the server stream as MP3 when the player reports an unsupported
  format; this is a compatibility fallback and is lossy.
- Reports now-playing to Navidrome when playback starts and submits the
  listening history after the Subsonic playback threshold is reached. Sonaris
  Listen separately counts active audio advancement (excluding pause/seek),
  stores qualified events in a persistent local outbox, and syncs them to its
  own API.
- Keeps Navidrome credentials in memory only. The optional remembered-login
  setting stores only the server URL and username; the password is never
  persisted and must be entered again after restarting the app.
- Uses the tested Subsonic scrobble threshold
  (`min(50% of track duration, 4 minutes)`).

The exact TV's OPUS and FLAC behavior is not yet validated. No format support
is advertised until direct playback and the scrobble history are verified on
the physical Q80D.

## Run locally

From the extracted project directory, start a local web server:

```sh
python3 -m http.server 8000
```

On Windows, `py -m http.server 8000` may be used instead. Then open
`http://localhost:8000` in a browser and connect to your Navidrome URL, for
example `https://music.example.com`. For development on a local network, HTTP
may be used, but credentials and library traffic are not encrypted; use HTTPS
for normal use. The optional remembered-login setting stores only the server
URL and username locally; the Navidrome password is not persisted.

The Navidrome server must allow requests from the app's origin (CORS). Browser
testing is useful for API and navigation work, but does not validate Tizen
AVPlay codecs or remote behavior on a physical TV.

## Sonaris Listen API

The independent Python/SQLite service uses only the standard library. On Termux
one installer sets it up, and `sonaris-listen pair` prints the address and the
one-time code to type in the app's Listen section. Installation, API reference,
backup/restore, and Docker instructions are in
[`listen-server/README.md`](./listen-server/README.md). The API stores only
hashes of tokens and codes and never receives Navidrome passwords.

## Windows desktop app

The project can also be opened as a Windows desktop app. To build the portable
x64 executable, install Node.js, open a terminal in the project directory, and
run:

```sh
npm install
npm run package:windows
```

The executable is created at `releases/Sonaris-KV-0.1.14-Windows.exe`. Copy it
to the Windows PC and double-click it; it does not require a separate browser
or Node.js installation. The app starts a local-only web server on
`http://127.0.0.1:38765`, so allow that origin in Navidrome's CORS settings if
the server rejects desktop connections. The port must be available. Playback
uses the browser audio player on PC; Samsung AVPlay is only available in the
Tizen TV app. Windows may show a SmartScreen warning because the executable is
not code-signed. The prebuilt executable is available from the
[GitHub Releases page](https://github.com/korvilash/SONARIS-KV/releases/latest).

After connecting to Navidrome for the first time, choose a nick to create the
account's one Sonaris-KV profile. Open Social to find another profile on the
same Navidrome server and send a friend request. Nicknames must be unique among
the profiles visible on that server; use the Social section to change your
nickname. Your current song is shared while you are connected. Profile metadata
and listening status are stored in public Navidrome playlist comments and may
be visible to other users of that server.

To use Ritmo, open its section and create a room. You can still enter an
eight-character code / Sonaris-KV invitation, or invite an existing friend
directly from the host room; the invited friend accepts from their Ritmo
section, where they can also reject it. Sent invitations show whether they are
pending, accepted, or rejected. All participants must be connected to the same
Navidrome server with separate user accounts. Ritmo's temporary public
playlists are visible to other users on that Navidrome instance while the room
is active and are cleaned up when it ends or its host heartbeat expires.

## Samsung TV packaging

`config.xml` is the Tizen Web Application manifest. A WGT must be signed with
Tizen author and distributor certificates before a TV will accept it. Install
Samsung Tizen Studio and its TV extension, create a certificate profile in
Certificate Manager, and add the target TV to the Samsung distributor
certificate when prompted. Keep the profile and private keys local.

Add Tizen Studio's CLI to `PATH`, set `TIZEN_SECURITY_PROFILE` to the exact
profile name from Certificate Manager, then run `npm run package:wgt`. This
creates `releases/Sonaris-KV.wgt` using Tizen's packager and that signing
profile. The previously published `Sonaris-KV-unsigned.wgt` was only a ZIP
archive and will be rejected by the TV; do not install it.

Install the newly generated WGT using Tizen Studio / TV extension and test it
on the intended TV model. Never commit or share signing keys or profiles.

## Tizen runtime and visual reference

This project is a bundled Tizen Web Application (`WGT`), not an external
website: its HTML, CSS, and JavaScript ship inside the package and run in
Tizen's application runtime. It does not embed external pages or iframes.
Playback uses Samsung's AVPlay TV API when available. It is therefore a
TV-specific Tizen application, but its interface is not a C/C++ native UI.
Samsung's TV SDK documentation describes the Tizen Studio and TV extensions
used to build, sign, simulate, inspect, and install these TV applications.
Rewriting this client as a different native application type is not validated
for the target Q80D distribution path and would put the existing API, playback,
lyrics, and playlist flows at risk; the current WGT runtime is retained.

The interface takes product-level inspiration from
[Spotify's TV redesign](https://newsroom.spotify.com/2023-11-09/find-your-favorite-audio-more-easily-with-the-redesigned-spotify-on-tv-experience/):
shortcuts and recently played content on Home, a dedicated Now Playing view,
and an accessible queue. Sonaris-KV applies those patterns with its own dark
palette and soft-orange accents, persistent navigation rail, and remote-focused
selection states; it does not copy Spotify's assets or interface.

I also reviewed the TV-first approaches in
[XTune](https://github.com/AaronHvang/XTune) (focused artwork cards and explicit
focus handoff), [Dink](https://github.com/Kirby1997/Dink-AndroidTVInternetMusicPlayer)
(remote-sized album cards, persistent mini-player, and strong focus rings), and
[Sonance 3](https://github.com/MrSimmo/sonance3) (D-pad focus zones and tested
focus paths). Their Android-native implementations are not copied; only the
interaction ideas that fit this Tizen WGT are applied.

References: [Samsung TV SDK installation](https://developer.samsung.com/smarttv/develop/getting-started/setting-up-sdk/installing-tv-sdk.html),
[Tizen Web Runtime](https://samsungtizenos.com/docs/application/web/guides/concepts/web-runtime),
[Samsung AVPlay API](https://developer.samsung.com/smarttv/develop/api-references/samsung-product-api-references/avplay-api.html),
[Subsonic API](https://www.subsonic.org/pages/api.jsp#getAlbumList2), and
[Navidrome's album-list implementation](https://github.com/navidrome/navidrome/blob/master/server/subsonic/album_lists.go).

## Target test environment

The target supplied for this project is a Samsung Q80D, model
`TQ65Q80DATXXC` (2024), with Navidrome `0.64.2-SNAPSHOT (1011457)`. The Tizen
version is not yet known. Samsung's [model support page](https://www.samsung.com/uk/support/model/TQ65Q80DATXXC/)
and [AVPlay API reference](https://developer.samsung.com/smarttv/develop/api-references/samsung-product-api-references/avplay-api.html)
identify the TV and player API; they do not prove direct OPUS/FLAC support for
this app. That still requires playback tests on the physical TV.

## Technical reference

[Sonance 3](https://github.com/MrSimmo/sonance3) separates its Subsonic API,
auth, player, and focus/navigation concerns. Its README reports native AVPlay
for supported formats and server-side MP3 transcoding for OPUS. This is a
useful implementation reference, not evidence that every Samsung TV supports
the same codecs. Sonaris-KV will validate the exact model/year and Navidrome
stream behavior before selecting its playback path.

Samsung's [AVPlay API reference](https://developer.samsung.com/smarttv/develop/api-references/samsung-product-api-references/avplay-api.html)
documents the TV playback API; codec support still needs to be checked against
the target model and confirmed with actual stream playback.
