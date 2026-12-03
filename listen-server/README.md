# Sonaris Listen

Servicio propio de historial musical para Sonaris KV. No usa Last.fm,
ListenBrainz ni servicios de almacenamiento externos. La base SQLite y la API
se ejecutan en el servidor que administra el usuario; la documentación HTTP
interactiva está disponible en `/docs`.

## Requisitos

- Python 3.10 o posterior.
- Termux actualizado, instalado desde F-Droid o GitHub. Si usas Termux:Boot,
  instálalo desde la misma fuente.
- Espacio libre y una copia externa de seguridad. La base activa debe estar en
  almacenamiento privado local, no en una carpeta compartida o temporal.

## Instalar en Termux

Instala el cliente Termux desde F-Droid o GitHub y, si aún no tienes el
checkout, clona el repositorio en `$HOME/SONARIS-KV`:

```sh
cd "$HOME"
git clone https://github.com/korvilash/SONARIS-KV.git
```

Si ya tienes el checkout, actualízalo desde la raíz del repositorio antes de
instalar o actualizar el servicio:

```sh
cd "$HOME/SONARIS-KV"
git pull --ff-only
```

Los siguientes comandos asumen que está en `$HOME/SONARIS-KV`. Si elegiste
otra ruta, usa esa ruta al ejecutar el script.

```sh
pkg update
pkg install python termux-services git
termux-setup-storage
cd "$HOME/SONARIS-KV/listen-server"
python -m venv "$HOME/sonaris-listen-venv"
"$HOME/sonaris-listen-venv/bin/pip" install -r requirements.txt
./termux/install-service.sh
```

El instalador crea `$HOME/.config/sonaris-listen/env.sh` y el servicio runit.
Revisa ese archivo: limita `SONARIS_LISTEN_CORS_ORIGINS` a los orígenes reales
de Sonaris KV (incluido `null` si el runtime Tizen lo requiere). No uses `*`
para una instancia con tokens personales.

Inicializa el esquema, crea la primera identidad y emite un token:

```sh
. "$HOME/.config/sonaris-listen/env.sh"
cd "$SONARIS_LISTEN_PROJECT/listen-server"
"$HOME/sonaris-listen-venv/bin/python" -m app.cli migrate
"$HOME/sonaris-listen-venv/bin/python" -m app.cli create-user \
  --navidrome-server "https://navidrome.example.net" \
  --username "usuario-navidrome" \
  --label "televisor"
```

La identidad debe coincidir con la URL de Navidrome y el nombre de usuario que
se escriben en Sonaris KV. El comando imprime una vez el token en claro: cópialo
en un gestor seguro. La base de datos conserva únicamente su hash. Para dar de
alta otra identidad, repite `create-user`. Para añadir otro dispositivo usa
`create-token --user-id UUID --label "dispositivo"`; revoca una instalación
perdida con `revoke-token --token-id UUID`.

Inicia y comprueba el servicio:

```sh
sv up sonaris-listen
sv up sonaris-listen-backup
sv status sonaris-listen
sv status sonaris-listen-backup
curl http://127.0.0.1:8765/healthz
```

## Conectar Sonaris KV con la API de Termux

1. Conecta el teléfono con Termux y el dispositivo que ejecuta Sonaris KV a la
   misma red Wi-Fi. En los ajustes de red de Android, busca la dirección IPv4
   del teléfono, por ejemplo `192.168.1.25`. El instalador configura la API
   para escuchar en todas las interfaces (`0.0.0.0`) en el puerto `8765`.
2. Desde el otro dispositivo, abre `http://192.168.1.25:8765/healthz`,
   sustituyendo la IP por la del teléfono. Debe responder `{"status":"ok"}`.
   No uses `localhost` en Sonaris KV: eso apuntaría al televisor o al equipo
   donde se ejecuta la aplicación, no al teléfono.
3. En Sonaris KV abre **Listen** e introduce la URL base de la API, sin
   `/api/v1`; por ejemplo, `http://192.168.1.25:8765`. Pega el token emitido
   por `create-user` y guarda la configuración. La identidad debe coincidir
   con el servidor Navidrome y el nombre de usuario de la sesión actual. La
   aplicación valida esa identidad antes de enviar escuchas.
4. Si el navegador muestra un error de CORS, edita
   `~/.config/sonaris-listen/env.sh` y añade a
   `SONARIS_LISTEN_CORS_ORIGINS` el origen exacto desde el que se carga Sonaris
   KV (esquema, host y puerto, sin ruta). En Tizen puede ser necesario incluir
   `null`. Reinicia el servicio con `sv restart sonaris-listen` después de
   cambiarlo; no configures `*`.

Si `/healthz` no responde desde el otro dispositivo, confirma que ambos están
en la misma Wi-Fi, que la red no tiene aislamiento entre clientes y que
`sv status sonaris-listen` indica que el servicio está activo. La opción de
guardar el token en Sonaris KV es opcional y el almacenamiento local del
navegador no está cifrado; si no la activas, tendrás que introducirlo de nuevo
al reiniciar la aplicación. La contraseña Navidrome no se envía al servicio
Listen ni se guarda en su base de datos.

Para acceso desde fuera del propio Termux usa HTTPS (por ejemplo, un proxy TLS
que controles) y una red/firewall restringidos. No expongas el puerto HTTP
8765 directamente a Internet: los tokens viajan en la cabecera `Authorization`.

## Servicio y arranque tras reiniciar Android

`termux-services` administra el proceso:

```sh
sv up sonaris-listen
sv down sonaris-listen
sv status sonaris-listen
sv restart sonaris-listen
sv up sonaris-listen-backup
sv down sonaris-listen-backup
```

Para iniciar al arrancar Android, instala Termux:Boot desde la misma fuente,
ábrelo una vez y crea `~/.termux/boot/start-sonaris-listen.sh`:

```sh
#!/data/data/com.termux/files/usr/bin/sh
termux-wake-lock
sv up sonaris-listen
sv up sonaris-listen-backup
```

Hazlo ejecutable con `chmod 700 ~/.termux/boot/start-sonaris-listen.sh`.
Android puede aplicar restricciones de batería; excluye Termux de la
optimización de batería si el fabricante lo permite. Termux:Boot no evita que
Android fuerce la detención de la aplicación.

## API v1

Todos los endpoints de usuario requieren `Authorization: Bearer <token>`.
El usuario se obtiene del token validado; no se acepta un `user_id` para
consultar ni escribir escuchas de otra persona.

| Método y ruta | Función |
| --- | --- |
| `GET /healthz` | Estado del proceso; no revela datos personales. |
| `GET /api/v1/me` | Identidad Navidrome asociada al token actual. |
| `POST /api/v1/scrobbles` | Registra un evento cualificado. |
| `GET /api/v1/me/history?period=this_month&limit=50&cursor=...` | Historial paginado. |
| `GET /api/v1/me/stats?period=all_time` | Totales y serie diaria. |
| `GET /api/v1/me/top/{tracks\|artists\|albums}?period=this_year&limit=10` | Rankings reales. |
| `GET /api/v1/me/activity?limit=20` | Actividad más reciente. |
| `GET /api/v1/me/wrapped/{year}` | Totales, rankings y agregados mensuales del año. |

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

La API valida que la duración y el tiempo escuchado cumplan el umbral
`min(50% de la duración, 240 segundos)` y exige timestamps con zona horaria.
`(user_id, event_id)` es único: reintentar un envío devuelve el registro
existente; otro ciclo de reproducción obtiene otro `event_id`.

## Datos, copias y restauración

La ubicación por defecto es `$HOME/sonaris-listen-data/listen.sqlite3`.
`SONARIS_LISTEN_DB` permite cambiarla. El esquema usa SQLite con WAL,
transacciones e índices; las migraciones se ejecutan con Alembic. No hay
limpieza automática ni endpoint de borrado.

Activa almacenamiento compartido con `termux-setup-storage` y crea una copia
consistente (la API puede seguir ejecutándose):

```sh
cd "$SONARIS_LISTEN_PROJECT/listen-server"
"$HOME/sonaris-listen-venv/bin/python" -m app.backup create
```

El destino predeterminado es
`~/storage/shared/SonarisListen/backups/`. Verifica una copia:

```sh
"$HOME/sonaris-listen-venv/bin/python" -m app.backup verify \
  "$HOME/storage/shared/SonarisListen/backups/listen-AAAAMMDDTHHMMSSZ.sqlite3"
```

El servicio `sonaris-listen-backup`, instalado junto a la API, crea una copia
al iniciarse y repite cada 24 horas. Puedes cambiar el intervalo en
`env.sh` mediante `SONARIS_LISTEN_BACKUP_INTERVAL` (segundos). Comprueba de
vez en cuando el estado del servicio y restaura una copia de prueba. No se
eliminan backups automáticamente; tras verificar y copiar archivos a otro
dispositivo, gestiona manualmente el espacio de la carpeta de copias. Estas
copias contienen historial privado; el almacenamiento compartido de Android
puede no respetar permisos Unix, así que protege el dispositivo y cifra las
copias cuando las traslades a otro medio.

Para recuperar, detén el servicio primero. La restauración hace una copia
previa automática de la base activa:

```sh
sv down sonaris-listen-backup
sv down sonaris-listen
"$HOME/sonaris-listen-venv/bin/python" -m app.backup restore \
  "$HOME/storage/shared/SonarisListen/backups/listen-AAAAMMDDTHHMMSSZ.sqlite3" \
  --confirm
sv up sonaris-listen
sv up sonaris-listen-backup
```

Conserva también copias fuera del teléfono. Desinstalar Termux elimina su
directorio privado; una copia únicamente en `$HOME` no protege ante esa
reinstalación. Restaurar un backup viejo puede eliminar del estado activo las
escuchas posteriores a esa copia; conserva el backup previo que crea el
comando y revisa su fecha antes de aceptar la recuperación.

## Actualizar sin perder el historial

Antes de actualizar, crea y verifica un backup. Actualiza el checkout a la
versión deseada y ejecuta:

```sh
"$SONARIS_LISTEN_PROJECT/listen-server/termux/update.sh"
```

El script instala dependencias, aplica migraciones hacia delante y reinicia
`sonaris-listen`; la DB permanece en `SONARIS_LISTEN_DB`. No borres
`$HOME/sonaris-listen-data` al actualizar.

## Docker / Linux

La misma API y migraciones se pueden ejecutar en Docker con un volumen
persistente:

```sh
cd listen-server
docker build -t sonaris-listen .
docker run -d --name sonaris-listen \
  -p 8765:8765 \
  -v "$HOME/sonaris-listen-data:/data" \
  -e SONARIS_LISTEN_CORS_ORIGINS="https://sonaris.example.net" \
  sonaris-listen
```

El contenedor ejecuta migraciones al arrancar; no elimines el volumen. Para
administrar usuarios ejecuta `python -m app.cli` dentro del mismo contenedor
con la misma variable `SONARIS_LISTEN_DB`.

## Historial anterior a Sonaris Listen

La instalación comienza a registrar desde que Sonaris KV envía eventos. Si
Navidrome solo conserva contadores o una última fecha, esos datos no permiten
reconstruir reproducciones fechadas. Esta primera versión no inventa escuchas
anteriores ni importa el esquema interno de Navidrome. Se podrá añadir un
importador idempotente para un archivo histórico verificable en una fase
posterior.
