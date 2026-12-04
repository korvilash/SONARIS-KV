# AGENTS.md

Guía para agentes que trabajen en Sonaris-KV. El detalle funcional está en
[`README.md`](./README.md) y el del servicio de historial en
[`listen-server/README.md`](./listen-server/README.md).

## Qué es

Cliente de música para Navidrome (API Subsonic/OpenSubsonic) con dos destinos:
escritorio Windows (Electron) y TV Samsung (Tizen WGT). El trabajo visual actual
prioriza escritorio con ratón y teclado, **sin romper el soporte Tizen**.
Aparte, `listen-server/` es un backend propio (Python + SQLite) para el
historial de escuchas.

## Mapa

| Ruta | Contenido |
| --- | --- |
| `index.html`, `styles.css` | Todo el marcado y los estilos |
| `js/app.js` | UI: vistas, renderizado, navegación, teclado/mando (fichero muy grande) |
| `js/player.js` | Reproducción (AVPlay o `<audio>`), cola, scrobble, letras (`SonarisKVPlayer`) |
| `js/subsonic-api.js` | Cliente Subsonic con MD5 propio (`SubsonicApi`) |
| `js/lyrics.js` | Letras: Navidrome, LRCLIB, Netease (`SonarisKVLyrics`) |
| `js/listen.js` | Cliente de Sonaris Listen y outbox persistente (`SonarisListen`) |
| `js/listen-view.js` | Vistas Listen y Wrapped (`SonarisListenView`) |
| `js/ritmo.js` | Escucha compartida (`SonarisKVRitmo`) |
| `js/social.js` | Perfiles y amigos (`SonarisKVSocial`) |
| `js/login-storage.js` | Recordar servidor y usuario (`SonarisLoginStorage`) |
| `desktop/main.cjs` | Electron: servidor estático en `127.0.0.1:38765` |
| `config.xml`, `scripts/package-wgt.sh` | Manifiesto y empaquetado Tizen |
| `tests/` | Tests JS con `node:test` |
| `listen-server/` | API (`app/`), scripts Termux, tests unittest |

## Comandos

```sh
npm install
npm test                  # node --test
npm run start:desktop
npm run package:windows   # releases/*.exe
npm run package:wgt       # requiere CLI de Tizen y TIZEN_SECURITY_PROFILE
npm run gallery:sync      # regenera assets/login-gallery/manifest.json
py -m http.server 8000    # probar en navegador
```

Servidor, desde `listen-server/`:

```sh
python -m unittest
python -m app.cli pair   # código para conectar un dispositivo
python run.py
```

## Convenciones del frontend

- `app.js` se está dividiendo por vistas (`*-view.js`); no añadirle vistas nuevas.
- Sin bundler, transpilador ni dependencias en tiempo de ejecución. Los scripts
  se cargan con `<script>` en `index.html` y **el orden importa**.
- `js/` usa sintaxis ES5: `var`, `function`, cadenas de promesas. No introducir
  `const`/`let`, arrow functions, `class`, `async` ni `?.`; la TV tiene un motor
  web antiguo (`required_version="5.0"`). Los tests sí usan JS moderno.
- Cada módulo es un IIFE que expone un global. Varios exportan además con
  `module.exports` para los tests.
- Los tests cargan los módulos con dobles de DOM y APIs (algunos con `vm`). Si
  un módulo pasa a usar una API o un elemento nuevo, actualizar el doble.
- Al cambiar un `.js` o `styles.css`, subir su `?v=N` en `index.html`.
- Mantener la navegación con mando: flechas, Enter, Escape/Back (`keyCode`
  10009), foco visible y objetivos grandes.
- CSS: considerar los fallbacks `.no-flex-gap` y `.tizen-tv`.
- Un fichero nuevo fuera de `js/` o `assets/` debe añadirse a `build.files` en
  `package.json` y a `scripts/package-wgt.sh`. Un tipo de fichero nuevo, a
  `contentTypes` en `desktop/main.cjs`.
- Textos de interfaz, mensajes de error y documentación en español.
- Commits en inglés los recientes; los anteriores mezclan inglés y español.

## Convenciones de listen-server

- Solo biblioteca estándar (Python 3.9+): en Termux no debe hacer falta pip ni
  compilar nada.
- Todo cambio de esquema es una entrada nueva al final de `MIGRATIONS` en
  `app/db.py`. La tabla `alembic_version` y el formato de fechas vienen de las
  bases ya desplegadas.
- `app/db.py` reconoce el esquema inicial sin versionar; no romper esa ruta.
- Un código `pair` puede añadir un dispositivo a una cuenta existente; una
  invitación nunca. No mezclarlos.
- El usuario se deduce siempre del token; nunca aceptar `user_id` del cliente
  en las rutas de la API.
- Solo se guardan hashes de tokens e invitaciones.
- El umbral de escucha es `min(50% de la duración, 240 s)`; cliente y servidor
  deben coincidir.
- Los scripts de `termux/` son `sh` para Android; mantener finales de línea LF.

## Privacidad y seguridad (no relajar)

- La contraseña de Navidrome vive solo en memoria; nunca se persiste ni se
  envía a Sonaris Listen o a servicios de letras.
- El token de Listen solo se guarda en el dispositivo si el usuario lo elige.
- Ritmo y Social usan playlists **públicas** de Navidrome como transporte: no
  meter ahí datos sensibles. Las playlists internas (prefijos
  `__sonaris_ritmo_v1_` y `__sonaris_social_v1_profile__`) se ocultan de la
  biblioteca. Cambiar el formato afecta a clientes ya desplegados.
- Nunca versionar claves ni perfiles de firma Tizen, tokens o bases de datos.

## Sin validar

- Reproducción OPUS/FLAC en la TV objetivo (Samsung Q80D `TQ65Q80DATXXC`). No
  anunciar soporte sin probarlo en el aparato.
- Las pruebas en navegador no validan AVPlay ni el mando físico.

## Al publicar una versión

- Subir la versión a la vez en `package.json`, `package-lock.json`,
  `config.xml` y el nombre del ejecutable citado en el README.
