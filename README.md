# Sonaris-KV

Sonaris-KV is a Samsung Tizen TV music client for Navidrome. It uses the
Subsonic/OpenSubsonic REST API and is designed for remote-first navigation.

## Current milestone

The initial milestones implement Navidrome connection, library browsing, and
the first playback path:

- Connects with Subsonic token authentication (`md5(password + salt)`).
- Loads artists, recent albums, genres, and playlists.
- Loads Navidrome's favorite songs and can add/remove songs using the
  Subsonic `star` and `unstar` endpoints.
- Opens albums and searches the library.
- Uses large focus targets and directional remote-key navigation.
- Plays the original stream through Samsung AVPlay when the Tizen API is
  present, or HTML audio during browser development.
- Retries the server stream as MP3 when the player reports an unsupported
  format; this is a compatibility fallback and is lossy.
- Sends a Navidrome scrobble after the Subsonic playback threshold is reached.
- Keeps the password in memory only; the server URL and username are not
  persisted either.
- Uses the tested Subsonic scrobble threshold
  (`min(50% of track duration, 4 minutes)`).

The exact TV's OPUS and FLAC behavior is not yet validated. No format support
is advertised until direct playback and the scrobble history are verified on
the physical Q80D.

## Run locally

Serve this directory over HTTP and open `index.html` in a browser. Connect to
your Navidrome URL, for example `https://music.example.com`. For development
on a local network, HTTP may be used, but credentials and library traffic are
not encrypted; use HTTPS for normal use.

The Navidrome server must allow requests from the app's origin (CORS). Browser
testing is useful for API and navigation work, but does not validate Tizen
AVPlay codecs or remote behavior on a physical TV.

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
