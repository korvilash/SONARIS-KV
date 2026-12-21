# Sonaris Listen

Servicio propio de historial musical para Sonaris KV. No usa Last.fm,
ListenBrainz ni almacenamiento externo: la API y la base SQLite viven en tu
teléfono (Termux) o en tu servidor. Solo necesita Python 3.9 o posterior; **no
hay que instalar paquetes con pip ni compilar nada**.

## Instalar en Termux

Instala Termux desde F-Droid o GitHub (no mezcles fuentes) y ejecuta:

```sh
pkg update && pkg install -y git
git clone https://github.com/korvilash/SONARIS-KV.git
sh SONARIS-KV/listen-server/termux/install.sh
```

El instalador añade Python y `termux-services`, crea la base, deja la API y la
copia diaria funcionando como servicios, activa el wake lock, prepara el
arranque automático e imprime la **dirección** y un **código** para conectar.

## Conectar Sonaris KV

1. Teléfono y PC en la misma Wi-Fi.
2. En Sonaris KV inicia sesión en Navidrome y abre **Listen**.
3. Escribe la dirección (por ejemplo `192.168.1.25`; la app añade `http://` y el
   puerto `8765`) y el código de 8 dígitos. Pulsa **Conectar**.

Para cada dispositivo nuevo, en Termux:

```sh
sonaris-listen pair
```

El código vale una vez, caduca en 15 minutos y generar otro anula el anterior.
No hace falta crear usuarios, copiar tokens ni configurar CORS. Si marcas
**Recordar este dispositivo**, el token se guarda sin cifrar; si no, al cerrar
la aplicación tendrás que emparejar de nuevo.

> Un código de `pair` da acceso al historial de la cuenta que indique quien lo
> use. Úsalo solo en tus dispositivos; para otras personas está `invite`.

La URL de Navidrome, junto con el usuario, identifica tu cuenta Listen. Si un
dispositivo entra con otra dirección (IP en uno y dominio en otro), añádela:

```sh
sonaris-listen add-url --username "usuario" --navidrome-server "http://192.168.1.5:4533"
```

Los dispositivos ya emparejados con esa dirección pasan a tu cuenta si todavía
no tenían escuchas; dos historiales con escuchas no se unen.

Sonaris envía la escucha tras 30 segundos de audio y actualiza el total cada
15 segundos de reproducción, al pausar, al terminar y al cambiar de canción.
Navidrome conserva su umbral de la mitad de la canción o cuatro minutos. Si el servidor no está disponible, queda en la cola del
dispositivo y se reintenta.

## Entrar sin código

Deja el campo del código vacío y Sonaris KV entra con la sesión de Navidrome. La
app recuerda la dirección y se reconecta sola. No envía la contraseña, sino una
prueba Subsonic (`md5` con sal) que Listen no guarda; quien la capturase podría
usarla en tu Navidrome, así que por HTTP úsalo solo en una red de confianza.

Listen solo la comprueba contra direcciones de confianza: las de las cuentas
administradoras (`sonaris-listen admin --username USUARIO`) y, si la defines en
`~/.config/sonaris-listen/env.sh`, `SONARIS_LISTEN_NAVIDROME_URL`. Define esta
si el servidor de Listen llega a Navidrome por otra dirección:

```sh
export SONARIS_LISTEN_NAVIDROME_URL='http://192.168.1.5:4533'
```

La app debe usar esa misma dirección o una de las de la cuenta administradora.

Las escuchas con fecha anterior al año 2000 o más de un día en el futuro se
consideran un reloj estropeado y se rechazan.

Las pistas de más de 20 minutos (sesiones, mezclas, audiolibros) no se guardan,
vengan de Sonaris o de otra app, y las que ya estuvieran guardadas no aparecen en
el historial, las estadísticas ni el Wrapped (siguen en la base de datos).

## Escuchas desde otras apps (Symphonium, web de Navidrome…)

Navidrome puede reenviar a Sonaris Listen lo que se escucha en cualquier cliente
que le envíe scrobbles. Conecta antes Sonaris KV (crea tu cuenta) y ejecuta:

```sh
sonaris-listen navidrome --username "usuario"
```

El comando muestra la variable `ND_LISTENBRAINZ_BASEURL` para la configuración de
Navidrome y el token que se pega en sus ajustes personales (**Scrobble to
ListenBrainz**). Activa también el scrobble en cada app.

- Cuenta desde que se activa; no recupera escuchas anteriores.
- Lo escuchado en Sonaris KV no se duplica.
- Navidrome no envía el tiempo escuchado: se anota el mínimo que cuenta
  (`min(50%, 240 s)`). Si la estimación no llega a 30 segundos, Listen espera el envío directo.
- La variable es global: ese Navidrome deja de poder usar el ListenBrainz oficial.
- Navidrome debe poder llegar a Sonaris Listen (misma red, VPN o túnel).

## Canciones con varios artistas

En los rankings de artistas y álbumes cuentan solo para el artista principal (el
primero que indica Navidrome); la canción conserva el crédito completo.

- Siempre se corta por `feat.`, `ft.`, `featuring`, `w/`, `/`, `•` y `;`.
- Por `,`, `&`, `x`, `y`, `con`, `with`… solo si lo de delante ya aparece como
  artista en tu historial, para no romper "Tyler, The Creator".
- Si la lista de Navidrome no coincide con el crédito, manda el crédito.
- Mayúsculas, acentos y puntuación no separan artistas ("J.Balvin", "J Balvin").

Se calcula al consultar, así que afecta también a lo ya guardado.

## Álbumes y archivos sustituidos

Una canción se identifica por título, artista principal y álbum (sin distinguir
mayúsculas, acentos ni puntuación). Si cambias el archivo por otro formato o
calidad, sigue sumando a la misma.

Para los álbumes, indica en `~/.config/sonaris-listen/env.sh` la base de
Navidrome; se abre solo para lectura:

```sh
export SONARIS_LISTEN_NAVIDROME_DB='/ruta/a/navidrome.db'
```

Un álbum colaborativo cuenta para su artista principal y uno de "Various
Artists" aparece sin artista. Sin esa variable se agrupa por álbum y artista de
cada canción.

La "primera canción del año" del Wrapped es la primera escucha desde el 1 de enero
(UTC), aunque el recuento haya empezado antes.

## Géneros, edad y estado musical

Todo se calcula al pedir el Wrapped y lo que falta se deja sin dato.

- **Géneros:** salen de las etiquetas de la biblioteca (requiere
  `SONARIS_LISTEN_NAVIDROME_DB`); "Hip-Hop" y "Hip Hop" cuentan una vez.
- **Edad musical:** la edad que aparenta quien escucha eso. Cada escucha mezcla
  el año de la canción (50 %), el del debut de su artista (10 %) y el de su
  último álbum (40 %); la edad es 18 más los años que han pasado desde esa fecha
  media (entre 12 y 90). Sin fechas fiables en la mitad de las escuchas, no se da.
- **Estado musical:** el hábito que más destaca entre fidelidad, un solo artista,
  repetición, discos escuchados en orden, artistas nuevos, estrenos, música
  antigua, variedad de géneros, canciones distintas, constancia, madrugada,
  mañana o fin de semana. Las horas son las del equipo que sirve Listen.

El año de debut se consulta en [MusicBrainz](https://musicbrainz.org): se envían
nombres de artistas, ningún dato de la cuenta. Solo vale si alguno de sus
lanzamientos coincide con algo escuchado. La consulta va en segundo plano al abrir
el Wrapped (unos segundos por artista); `sonaris-listen debuts` la adelanta y
`SONARIS_LISTEN_MUSICBRAINZ=0` la desactiva.

## Comandos

| Comando | Función |
| --- | --- |
| `sonaris-listen pair` | Código para un dispositivo tuyo |
| `sonaris-listen status` | Estado, dirección y totales |
| `sonaris-listen debuts` | Buscar ya los años de debut para la edad musical |
| `sonaris-listen start` / `stop` / `restart` | Controlar los servicios |
| `sonaris-listen logs` | Últimas líneas del registro |
| `sonaris-listen update` | `git pull`, copia previa, migración y reinicio |
| `sonaris-listen backup` | Copia de seguridad ahora |
| `sonaris-listen restore RUTA` | Restaurar una copia (solo acepta copias de Sonaris Listen) |
| `sonaris-listen navidrome --username USUARIO` | Recibir las escuchas de otras apps |
| `sonaris-listen devices` | Dispositivos y sus tokens |
| `sonaris-listen add-url …` | Aceptar otra URL de tu Navidrome |
| `sonaris-listen revoke-token --token-id ID` | Retirar el acceso a uno |
| `sonaris-listen invite` | Invitación para otra persona |
| `sonaris-listen admin --username USUARIO` | Permite a esa cuenta administrar el Wrapped |
| `sonaris-listen tunnel` | Túnel de Cloudflare |

## Para que Android no lo detenga

El instalador deja tres defensas: `runsv` reinicia Listen si muere, un vigilante
lo reinicia si deja de responder y, con Termux:API, una tarea de Android cada 15
minutos vuelve a levantar los servicios si el sistema cerró Termux (Android la
aplaza mientras no haya red). Aun así:

- En Android 12 o posterior, activa **Desactivar restricciones de procesos
  secundarios** en las opciones de desarrollador.
- Tras reiniciar el teléfono, desbloquéalo una vez.

## Qué pasa con las escuchas si algo falla

Cada escucha aceptada ya está en disco (SQLite WAL con `synchronous=FULL`). Si
Listen está apagado o falla, Sonaris KV la guarda en su cola y Navidrome en la
suya, y la reenvían después. Las copias se hacen cada 6 horas si hay datos
nuevos; están en el mismo teléfono, así que copia alguna fuera de él.


- Desactiva la optimización de batería para Termux.
- Para arrancar al encender el teléfono, instala **Termux:Boot** desde la misma
  fuente y ábrelo una vez; el instalador ya dejó el script en
  `~/.termux/boot/start-sonaris-listen.sh`.
- Reserva la IP del teléfono en el router para que no cambie.
- Ejecuta una vez `termux-setup-storage` para que las copias queden en el
  almacenamiento compartido.

## Actualizar desde la versión anterior (FastAPI)

La base de datos, los tokens y `env.sh` se conservan:

```sh
cd "$HOME/SONARIS-KV"
git pull --ff-only
sh listen-server/termux/install.sh
```

Después puedes borrar el entorno virtual antiguo con
`rm -r "$HOME/sonaris-listen-venv"` y, si no los usas para otra cosa,
desinstalar `rust` y `clang`. Si creaste tu propio script en `~/.termux/boot/`,
comprueba que no duplica el nuevo. La documentación interactiva `/docs` ya no
existe.

## Problemas de conexión

- Abre `http://IP-DEL-TELÉFONO:8765/healthz` desde el PC: debe mostrar
  `"status": "ok"`. Si no, revisa `sonaris-listen status` y `logs`, y que la red
  no aísle dispositivos (habitual en redes de invitados).
- Si `/healthz` abre pero la app no conecta, y la sirves desde un origen propio,
  añádelo a `SONARIS_LISTEN_CORS_ORIGINS` en
  `~/.config/sonaris-listen/env.sh` y ejecuta `sonaris-listen restart`. Sin esa
  variable se permiten el escritorio y `localhost:8000`. Si tu `env.sh`
  ya la define, se usa tal cual.
- Si `sonaris-listen start` no arranca tras instalar, cierra Termux por completo
  y vuelve a abrirlo.

La conexión HTTP es solo para una red local de confianza (o una VPN como
Tailscale). **No reenvíes el puerto 8765 a Internet.**

## Social, Ritmo y acceso para tus amigos

Las salas de Ritmo (`/api/v1/ritmo`) están en memoria: reiniciar Listen las cierra.

Para que el invitado oiga lo mismo que el anfitrión casi al instante, Listen no obliga a sondear:
cada sala tiene un número de revisión (`rev`) que sube cuando cambia algo real (pausa, reanudar, salto,
cambio de canción o de cola, participantes, solicitudes). Un invitado que envía `sync` con `since`
(la última `rev` recibida) y `hold` (segundos, hasta 8) deja la petición abierta hasta que cambie o
venza el tiempo; la respuesta indica `heldMs` (lo que esperó, para medir la red). El anfitrión puede
indicar `delayMs` en `playback` (lo que tarda su mensaje en llegar) para que la edad de la posición sea
exacta. Los clientes antiguos que no envían `since` siguen funcionando como antes.

Social (nicks, amistades y canción actual) se guarda en esta base. La API es
`GET`/`POST /api/v1/social` y solo modifica la cuenta del token.

La app busca Listen en `<dirección de Navidrome>/listen`. Si publicas Navidrome
con nginx, añade dentro de su bloque `server` y recarga con `nginx -s reload`:

```nginx
location /listen/ {
    proxy_pass http://127.0.0.1:8765/;
    proxy_set_header CF-Connecting-IP $remote_addr;
}
```

## Acceso desde fuera de casa (Cloudflare Tunnel)

La API pasa a escuchar solo en `127.0.0.1` y no se abren puertos en el router.
Cloudflare retransmite el tráfico, así que procesa metadatos de conexión; si no
aceptas ese intermediario, no lo actives. Necesitas un dominio en Cloudflare y
un túnel con un hostname público dirigido a `http://127.0.0.1:8765`. Después:

```sh
sonaris-listen tunnel
sonaris-listen restart
```

Pide el token del túnel (sin mostrarlo) y la URL pública. Desde entonces `pair`
muestra esa URL. La app exige HTTPS fuera de la red local. Si usas la app desde
una web propia, añade su origen a `SONARIS_LISTEN_CORS_ORIGINS`.

## Invitar usuarios

```sh
sonaris-listen invite --expires-in-days 7
```

Entrega el código por un canal privado. La persona lo escribe en el mismo campo
**Código** de la app. Una invitación solo crea cuentas nuevas, nunca accede a una
existente, y se puede anular con `revoke-invite --invite-id ID`. Quien no marque
«Recordar» debe guardar el token que muestra la app. El servicio no está
dimensionado para muchos usuarios.

## Tokens a mano

Sigue siendo posible, desde **Usar un token** en la app:

```sh
sonaris-listen create-user --navidrome-server "https://navidrome.example.net" --username "usuario"
sonaris-listen create-token --user-id "ID-DEL-USUARIO" --label "portatil"
```

El servidor nunca recibe la contraseña de Navidrome y solo guarda hashes de
tokens y códigos.

## API v1

Todos los endpoints de usuario requieren `Authorization: Bearer <token>`.
`POST /api/v1/register` (código de un solo uso) y `POST /api/v1/login` (sesión de Navidrome) son las excepciones. El usuario se obtiene del token validado; no se acepta un
`user_id` para consultar ni escribir escuchas de otra persona.

| Método y ruta | Función |
| --- | --- |
| `GET /healthz` | Estado del proceso; no revela datos personales. |
| `POST /api/v1/register` | Consume un código (emparejamiento o invitación) y devuelve un token. |
| `POST /api/v1/login` | Comprueba la sesión en Navidrome (`salt`, `token`) y devuelve un token de Listen. |
| `GET /api/v1/me` | Identidad Navidrome asociada al token actual. |
| `POST /api/v1/scrobbles` | Registro de clientes anteriores. |
| `POST /api/v1/scrobbles/progress` | Total acumulado desde 30 segundos. Solo aumenta el tiempo del mismo evento, perfil, pista e inicio. |
| `GET /1/validate-token`, `POST /1/submit-listens` | Compatibles con ListenBrainz, para Navidrome (`Authorization: Token <token>`). |
| `GET /api/v1/me/history?period=this_month&limit=50&cursor=...` | Historial paginado. |
| `GET /api/v1/me/stats?period=all_time` | Totales y serie diaria. |
| `GET /api/v1/me/top/{tracks\|artists\|albums}?period=this_year&limit=10` | Rankings reales. |
| `GET /api/v1/me/activity?limit=20` | Actividad más reciente. |
| `GET /api/v1/me/wrapped/{year}` | Totales, rankings, géneros, edad y estado musical del año (403 si está bloqueado, 404 si no existe). |
| `GET /api/v1/me/wrapped/{year}?preview=1` | Vista previa privada del perfil administrador. Incluye la última escucha computada. Sin publicación ni playlist. |
| `GET /api/v1/me/wrapped/{year}?preview=users` | Resumen de los perfiles de la biblioteca de confianza. Solo administradores. |
| `GET /api/v1/me/wrapped/{year}?preview=1&profile={id}` | Vista previa del perfil seleccionado. Solo administradores de Listen. |
| `GET /api/v1/wrapped` | Ediciones (año, desde, hasta, abierta) y si la cuenta es administradora. |
| `POST /api/v1/wrapped` | Solo administradores. Publicar o bloquear una edición cerrada y retirar o recuperar pruebas antiguas. |

El Wrapped mantiene las 20 primeras canciones en `top_tracks`. Para crear la
playlist, `playlist_tracks` contiene hasta 100 candidatas del mismo usuario y
periodo. Si `playlist_more` es verdadero y faltan canciones disponibles, se puede
pedir la siguiente página con `?playlist_offset=100`, luego 200 y así sucesivamente.
Estas páginas solo devuelven `playlist_tracks` y `playlist_more`.

En **Administrar Wrapped**, pulsa **Vista previa privada** para consultar tu propio
recuento y abrir las historias sin desbloquearlas para nadie. **Actualizar recuento**
vuelve a consultar Listen. Al salir o cerrar las historias se recupera el estado
público. La vista previa no se guarda ni modifica las fechas de la edición.

El **Resumen de usuarios** permite consultar cada perfil de la biblioteca de confianza
y abrir sus historias sin iniciar sesión como esa persona. Incluye cuentas sin escuchas.
La fecha mostrada es la última escucha computada en esa edición, no la hora de
sincronización. La vista privada no permite compartir historias ni guardar playlists.

**Calendario fijo en UTC.** El Wrapped de un año empieza el 20 de diciembre
del año anterior a las 00:00 y cuenta hasta el 28 de noviembre incluido. El
límite excluido es el 29 de noviembre a las 00:00. Del 29 de noviembre al 19 de
diciembre, ambos incluidos, las escuchas permanecen en el historial y en las
estadísticas de Listen y nunca se asignan a un Wrapped. Se usa `started_at`,
incluso al sincronizar sin conexión. Una escucha válida recibida tarde puede
actualizar el resultado publicado.

**Publicación manual.** El 29 de noviembre el recuento queda cerrado y
bloqueado. Solo el administrador puede publicar con
`{"year":2026,"unlocked":true}` o volver a bloquear con `false`. El 20 de
diciembre aparece el siguiente año bloqueado, con «Año anterior» para consultar
la edición publicada. Los años se generan al consultar Listen, hasta 9998.
No se pueden adelantar, reabrir, programar ni cambiar sus fechas.

**Actualización.** Haz antes una copia con `sonaris-listen backup`. No se
reescriben las escuchas ni las fechas históricas de SQLite. Al consultar
cualquier edición, Listen aplica el intervalo oficial incluso si se habían
guardado fechas personalizadas. Los resultados pueden cambiar si las fechas
anteriores eran distintas. La opción `fixed_calendar` identifica el nuevo
calendario. Los desbloqueos adelantados detectados durante el recuento o antes
quedan pendientes de publicación manual, con una marca en `settings`.

**Pruebas antiguas.** Las ediciones futuras creadas por versiones anteriores
no aparecen en el selector ni admiten consultas de estadísticas. El panel del
último año permite al administrador retirar la prueba más adelantada, con
confirmación. La acción `remove` recibe `year`, `from` y el año como texto en
`confirm`. La prueba se archiva en `settings`. La acción `restore` la recupera
por año mientras sea futura, sin publicarla. El calendario oficial continúa
automáticamente aunque se haya retirado la prueba.

El alta acepta `invite_code` (código de `pair` o de invitación),
`navidrome_server`, `navidrome_username` y `label`, y devuelve `user_id`,
`token` y `kind` (`pair` o `invite`). El código se consume de forma atómica. Hay
un límite de 10 intentos por IP y 100 códigos erróneos en total cada 10 minutos.

`period` acepta `this_week`, `last_week`, `this_month`, `last_month`,
`this_year`, `last_year` y `all_time`; los intervalos usan UTC y semanas que
comienzan el lunes. Historial y estadísticas no tienen retención automática.
`limit` solo pagina la respuesta, no elimina datos.

Ejemplo mínimo del cuerpo de `POST /api/v1/scrobbles`:

```json
{
  "event_id": "6072fa48-b274-49e3-a190-d53c1b445cd4",
  "track_id": "navidrome-song-id",
  "title": "Canción",
  "artist": "Artista",
  "album": "Álbum",
  "artist_id": "navidrome-artist-id",
  "album_id": "navidrome-album-id",
  "version": null,
  "duration_seconds": 300,
  "listened_seconds": 150,
  "started_at": "2026-12-02T20:00:00Z",
  "scrobbled_at": "2026-12-02T20:02:30Z"
}
```

La ruta antigua valida que la duración y el tiempo escuchado cumplan el umbral
`min(50% de la duración, 240 segundos)` y exige timestamps con zona horaria.
`(user_id, event_id)` es único: reintentar un envío devuelve el registro
existente; otro ciclo de reproducción obtiene otro `event_id`.

Actualiza Listen antes de los clientes. La ruta nueva conserva el mayor total
recibido y no modifica eventos directos antiguos. No requiere migración.

## Datos, copias y restauración

La base está en `$HOME/sonaris-listen-data/listen.sqlite3`
(`SONARIS_LISTEN_DB` permite cambiarla). Usa WAL y `synchronous=FULL`; las
migraciones se aplican solas al arrancar. No hay limpieza automática.

El servicio de copias crea una al arrancar y otra cada 24 horas
(`SONARIS_LISTEN_BACKUP_INTERVAL`, en segundos), verificando su integridad. Van a
`~/storage/shared/SonarisListen/backups/`, o a `~/sonaris-listen-data/backups/`
si no hay almacenamiento compartido. No se borran solas: gestiona el espacio.

```sh
sonaris-listen backup
sonaris-listen restore ~/storage/shared/SonarisListen/backups/listen-FECHA.sqlite3
```

Restaurar detiene la API, copia antes la base activa y la vuelve a arrancar; se
pierden del estado activo las escuchas posteriores a la copia restaurada. Las
copias contienen historial privado y no protegen de la pérdida del teléfono:
guarda también alguna en otro dispositivo.

## Docker / Linux

Sin Docker, desde `listen-server/`: `python run.py` (y `python -m app.cli pair`).
Con Docker:

```sh
cd listen-server
docker build -t sonaris-listen .
docker run -d --name sonaris-listen -p 8765:8765 \
  -v "$HOME/sonaris-listen-data:/data" sonaris-listen
docker exec sonaris-listen python -m app.cli pair
```

Dentro del contenedor la IP que muestra `pair` es la interna: usa la del equipo
anfitrión.

## Tests

```sh
python -m unittest
```

## Historial anterior a Sonaris Listen

La instalación comienza a registrar desde que Sonaris KV envía eventos. Si
Navidrome solo conserva contadores o una última fecha, esos datos no permiten
reconstruir reproducciones fechadas. Esta primera versión no inventa escuchas
anteriores ni importa el esquema interno de Navidrome. Se podrá añadir un
importador idempotente para un archivo histórico verificable en una fase
posterior.
