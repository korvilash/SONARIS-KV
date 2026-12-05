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
- Keeps Navidrome credentials in memory only. The optional remembered-login
  setting stores only the server URL and username; the password is never
  persisted and must be entered again after restarting the app.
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
for normal use. The optional remembered-login setting stores only the server
URL and username locally; the Navidrome password is not persisted.

The Navidrome server must allow requests from the app's origin (CORS).

## Sonaris Listen API

The independent Python/SQLite service uses only the standard library. On Termux
one installer sets it up, and `sonaris-listen pair` prints the address and the
one-time code to type in the app's Listen section. Installation, API reference,
backup/restore, and Docker instructions are in
[`listen-server/README.md`](./listen-server/README.md). The API stores only
hashes of tokens and codes and never receives Navidrome passwords.

## Windows desktop app

To build the portable
x64 executable, install Node.js, open a terminal in the project directory, and
run:

```sh
npm install
npm run package:windows
```

The executable is created at `releases/Sonaris-KV-0.1.48-Windows.exe`. Copy it
to the Windows PC and double-click it; it does not require a separate browser
or Node.js installation. The app starts a local-only web server on
`http://127.0.0.1:38765`, so allow that origin in Navidrome's CORS settings if
the server rejects desktop connections. The port must be available. Windows may show a SmartScreen warning because the executable is
not code-signed. The prebuilt executable is available from the
[GitHub Releases page](https://github.com/korvilash/SONARIS-KV/releases/latest).

After connecting to Navidrome for the first time, choose a nick to create the
account's one Sonaris-KV profile. Open Social to find another profile on the
same Navidrome server and send a friend request, which can be accepted or
rejected; the Social tab shows how many are waiting. You can play the song a
friend is listening to. Nicknames must be unique among
the profiles visible on that server; use the Social section to change your
nickname. Your current song is shared while you are connected. Profile metadata
and listening status are stored in public Navidrome playlist comments and may
be visible to other users of that server.

To use Ritmo, open its section and create a room. You can still enter an
eight-character code / Sonaris-KV invitation, or invite an existing friend
directly from the host room; the invited friend accepts from their Ritmo
section, where they can also reject it. Sent invitations show whether they are
pending, accepted, or rejected. Inside a room anyone can search songs (guests
request them), see what plays next, and the host can expel a guest. All participants must be connected to the same
Navidrome server with separate user accounts. Ritmo's temporary public
playlists are visible to other users on that Navidrome instance while the room
is active and are cleaned up when it ends or its host heartbeat expires.

## Technical reference

[Subsonic API](https://www.subsonic.org/pages/api.jsp#getAlbumList2) and
[Navidrome's album-list implementation](https://github.com/navidrome/navidrome/blob/master/server/subsonic/album_lists.go).

The Samsung TV (Tizen) build was discontinued; commit `6d14f38` is the last one
that includes its packaging.
