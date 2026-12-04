# Sonaris Listen

Servicio propio de historial musical para Sonaris KV. No usa Last.fm,
ListenBrainz ni servicios de almacenamiento externos. La base SQLite y la API
se ejecutan en el servidor que administra el usuario; la documentación HTTP
interactiva está disponible en `/docs`.

## Instalación completa desde cero en Termux

El flujo es: Sonaris KV detecta una escucha cualificada y la envía por la red
local a la API de Termux; la API autentica el token y guarda el evento en
`$HOME/sonaris-listen-data/listen.sqlite3`. No se necesita Last.fm,
ListenBrainz ni un servidor externo. Termux debe permanecer activo y conectado
a la red para recibir eventos.

### Antes de empezar

- Un teléfono Android con Termux actualizado. Instala Termux desde F-Droid o
  GitHub, no mezcles fuentes. Para el arranque automático, instala Termux:Boot
  desde la misma fuente.
- Sonaris KV y Navidrome ya funcionando. El servidor Navidrome debe ser
  accesible tanto desde el dispositivo Sonaris KV como desde el teléfono
  cuando crees la identidad.
- Teléfono y televisor/PC en la misma red Wi-Fi para la conexión local inicial.
- Espacio libre en el teléfono y un destino externo donde conservar backups.

### 1. Instalar Termux y descargar el repositorio

Abre Termux y actualiza los paquetes. Instala Git antes de clonar el
repositorio:

```sh
pkg update
pkg install git
```

Descarga el repositorio:

```sh
cd "$HOME"
git clone https://github.com/korvilash/SONARIS-KV.git
```

Si ya tienes el repositorio, no lo clones otra vez; actualiza el checkout:

```sh
cd "$HOME/SONARIS-KV"
git pull --ff-only
```

### 2. Instalar dependencias y el servicio

Instala Python, el supervisor runit, `curl` para comprobar la conexión y un
editor de texto. `rust` y `clang` permiten compilar `pydantic-core`: PyPI no
publica wheels de esa dependencia para Android/Termux y `rustup` no admite el
target de Termux.

```sh
pkg install python termux-services curl nano rust clang
termux-setup-storage
```

Acepta el permiso de almacenamiento que solicita Android. La base de datos
activa seguirá en el almacenamiento privado de Termux; el permiso se necesita
para poder escribir backups en el almacenamiento compartido.

Instala las dependencias de Python en un entorno virtual y crea los servicios:

```sh
cd "$HOME/SONARIS-KV/listen-server"
python -m venv "$HOME/sonaris-listen-venv"
"$HOME/sonaris-listen-venv/bin/pip" install -r requirements.txt &&
  ./termux/install-service.sh
```

El instalador crea la configuración
`$HOME/.config/sonaris-listen/env.sh`, la base de datos persistente y los
servicios `sonaris-listen` y `sonaris-listen-backup`. Si Termux solicita
reiniciar la sesión para activar `termux-services`, cierra y vuelve a abrir
Termux antes de continuar.
Si `pip install` falla, no continúes con los siguientes pasos: el instalador
también comprueba que las dependencias estén disponibles antes de crear los
servicios.

### 3. Configurar red y CORS

Abre la configuración:

```sh
nano "$HOME/.config/sonaris-listen/env.sh"
```

Comprueba que estas variables estén presentes:

```sh
export SONARIS_LISTEN_HOST='0.0.0.0'
export SONARIS_LISTEN_PORT='8765'
```

`0.0.0.0` permite que otros dispositivos de la red local lleguen al teléfono.
El puerto de la API es `8765`. No cambies la ruta de `SONARIS_LISTEN_DB` salvo
que hayas elegido y preparado otra ubicación persistente.

Configura `SONARIS_LISTEN_CORS_ORIGINS` con el origen exacto donde se abre
Sonaris KV. Un origen incluye esquema, host y puerto, pero no una ruta. Por
ejemplo, si Sonaris KV se abre desde el servidor local de desarrollo o desde
la aplicación de escritorio:

```sh
export SONARIS_LISTEN_CORS_ORIGINS='http://localhost:8000,http://127.0.0.1:38765,null'
```

Con Tizen puede ser necesario `null`. Conserva solo los orígenes que realmente
utilices; para otra web o dominio, sustituye o añade su origen real, por
ejemplo `https://sonaris.example.net`. No copies el ejemplo sin adaptarlo y
no uses `*`. Guarda el archivo en nano con `Ctrl+O`, `Enter` y sal con
`Ctrl+X`. Si cambias esta configuración después, reinicia la API con
`sv restart sonaris-listen`.

### 4. Crear la base de datos, la identidad y el token

Ejecuta la migración para crear el esquema SQLite y crea una identidad Listen
para la cuenta de Navidrome que usarás en Sonaris KV:

```sh
. "$HOME/.config/sonaris-listen/env.sh"
cd "$SONARIS_LISTEN_PROJECT/listen-server"
"$HOME/sonaris-listen-venv/bin/python" -m app.cli migrate
"$HOME/sonaris-listen-venv/bin/python" -m app.cli create-user \
  --navidrome-server "https://navidrome.example.net" \
  --username "usuario-navidrome" \
  --label "televisor"
```

El archivo `env.sh` no se ejecuta directamente: cárgalo en la sesión actual
con el comando `.` mostrado arriba para que se definan
`SONARIS_LISTEN_PROJECT` y las demás variables.

Reemplaza la URL y el nombre de usuario por los que utilizas al entrar a
Navidrome desde Sonaris KV. La URL debe ser la dirección base de Navidrome,
incluido un prefijo de ruta si tu instalación lo usa, pero sin usuario,
contraseña, query ni fragmento. El username debe coincidir exactamente con
la cuenta conectada en Sonaris KV.

El comando imprime un token una sola vez. Cópialo ahora en un gestor seguro:
no se puede recuperar después y no lo compartas ni lo añadas al repositorio.
La base de datos almacena solo el hash del token. No introduzcas aquí la
contraseña de Navidrome: Sonaris Listen no la recibe ni la necesita.

### 5. Iniciar y comprobar los servicios

```sh
sv up sonaris-listen
sv up sonaris-listen-backup
sv status sonaris-listen
sv status sonaris-listen-backup
curl http://127.0.0.1:8765/healthz
```

La respuesta correcta incluye `"status":"ok"`. El segundo servicio crea un
backup al arrancar y luego cada 24 horas. Si el estado no muestra ambos
servicios activos, revisa la configuración y vuelve a iniciarlos con `sv up`.

### 6. Conectar Sonaris KV al servidor Termux

1. Deja el teléfono con Termux y el televisor/PC en la misma Wi-Fi. En los
   ajustes de Android busca la dirección IPv4 del teléfono; por ejemplo,
   `192.168.1.25`. Es preferible reservar esa dirección en el router para que
   no cambie.
2. Desde el dispositivo que ejecuta Sonaris KV, abre
   `http://192.168.1.25:8765/healthz`, sustituyendo el ejemplo por la IP real.
   Debe aparecer una respuesta con `"status":"ok"`. Si no carga, ve a
   **Solución de problemas** más abajo.
3. En Sonaris KV inicia sesión en Navidrome con la cuenta para la que acabas
   de crear la identidad. Abre la sección **Listen**. En **URL de la API**
   escribe `http://192.168.1.25:8765` (la URL base; no agregues `/api/v1` ni
   `/healthz`). En **Token de Sonaris Listen**, pega el token del paso 4.
4. Pulsa **Probar y conectar**. La aplicación valida que el token pertenezca
   al mismo servidor y usuario de Navidrome conectados; si no coinciden,
   verifica que usaste la identidad correcta al crear el usuario. Marca
   **Guardar el token en este dispositivo** solo si aceptas que se guarde en
   el almacenamiento local del navegador, que no está cifrado.
5. Reproduce música desde Sonaris KV. La escucha se envía cuando cumple el
   umbral `min(50% de la duración, 240 segundos)` de audio realmente avanzado;
   pulsar Play, pausar o buscar hacia delante no basta. Si Termux o la red
   están desconectados, los eventos cualificados quedan en la cola local y se
   reintentan cuando vuelve la conexión.

No uses `localhost` como URL de API en el televisor o PC: significaría el
propio televisor/PC, no el teléfono Android. Solo utiliza `127.0.0.1` si
Sonaris KV y la API se ejecutan en el mismo dispositivo.

### Solución de problemas de conexión

- **`/healthz` no abre desde el televisor/PC:** confirma que `sv status
  sonaris-listen` está activo, que la URL usa la IP Wi-Fi del teléfono y que
  ambos dispositivos están en la misma red. Algunas redes de invitados
  bloquean la comunicación entre dispositivos (aislamiento de clientes).
- **`/healthz` abre, pero Sonaris KV muestra CORS:** añade a
  `SONARIS_LISTEN_CORS_ORIGINS` el origen exacto donde se carga Sonaris KV.
  `http://192.168.1.25:8765` es la dirección de la API, no el origen de la
  aplicación. En Tizen puede hacer falta el origen `null`. Reinicia la API
  con `sv restart sonaris-listen`.
- **Error de identidad/token:** vuelve a iniciar sesión en Navidrome y
  compara servidor y username con los usados en `create-user`. Un token
  revocado o de otra cuenta no sirve.
- **Android detiene el servicio:** desactiva la optimización de batería para
  Termux y mantén el teléfono alimentado cuando sea necesario. Para el inicio
  automático, sigue la sección siguiente.

La conexión HTTP descrita aquí es solo para una red local de confianza. No
abras/reenvíes el puerto `8765` en el router a Internet. Para ofrecer el
servicio globalmente, usa el túnel HTTPS de la siguiente sección.

### Eventos rechazados y desconexión

Si la API rechaza una escucha (HTTP 400, 413 o 422), la aplicación la aparta sin
borrarla, sigue enviando las demás y la reintenta al volver a conectar. El botón
**Desconectar y olvidar el token** de la sección Listen borra el token del
dispositivo; la cola pendiente se conserva.

El límite de registros solo usa la cabecera `cf-connecting-ip` cuando la
petición llega desde el propio equipo (`cloudflared`).

## Acceso global desde Termux

Este despliegue publica la API mediante Cloudflare Tunnel; la API escucha solo
en `127.0.0.1` y no requiere abrir puertos en el router. La base de datos
principal y las copias siguen en el teléfono. Cloudflare retransmite las
solicitudes públicas, por lo que procesa metadatos de conexión y tráfico de la
API. Si no aceptas ese intermediario, no actives el túnel.

Si ya tienes una instalación Termux, primero actualiza el repositorio y ejecuta
su actualización controlada. Crea y verifica un backup antes de actualizar,
aplica las migraciones y conserva la base existente:

```sh
cd "$HOME/SONARIS-KV"
git pull --ff-only
"$HOME/SONARIS-KV/listen-server/termux/update.sh"
```

La migración reconoce de forma conservadora el esquema inicial sin versión que
puede dejar una instalación antigua; si encuentra un esquema parcial, se
detiene en lugar de modificarlo.

Necesitas un dominio en Cloudflare y una aplicación Sonaris disponible por
HTTPS. En el panel de Cloudflare, crea un túnel con un hostname público, por
ejemplo `listen.tudominio.net`, dirigido al servicio local
`http://127.0.0.1:8765`. No publiques el servidor HTTP directamente.

Instala el cliente de Termux:

```sh
pkg install cloudflared
```

Edita la configuración y cambia el host a loopback. `SONARIS_LISTEN_CORS_ORIGINS`
debe contener el origen exacto de la aplicación Sonaris (no la URL de la API):

```sh
nano "$HOME/.config/sonaris-listen/env.sh"
```

Por ejemplo:

```sh
export SONARIS_LISTEN_HOST='127.0.0.1'
export SONARIS_LISTEN_CORS_ORIGINS='https://sonaris.tudominio.net'
export SONARIS_LISTEN_BACKUP_INTERVAL='86400'
```

Si también usas una aplicación Tizen o Electron con origen `null`, inclúyelo
explícitamente, separado por comas. No uses `*`. Reinicia la API:

```sh
sv restart sonaris-listen
```

Guarda el token del túnel del panel de Cloudflare en un archivo privado. El
comando no muestra el token mientras lo escribes ni lo guarda en el historial:

```sh
mkdir -p "$HOME/.config/sonaris-listen"
chmod 700 "$HOME/.config/sonaris-listen"
umask 077
printf "Pega el token del túnel: "
IFS= read -r -s TUNNEL_TOKEN
printf '\n'
printf '%s\n' "$TUNNEL_TOKEN" > "$HOME/.config/sonaris-listen/tunnel-token"
unset TUNNEL_TOKEN
chmod 600 "$HOME/.config/sonaris-listen/tunnel-token"
```

Instala e inicia el servicio persistente del túnel:

```sh
"$SONARIS_LISTEN_PROJECT/listen-server/termux/install-tunnel-service.sh"
sv up sonaris-listen-tunnel
sv status sonaris-listen-tunnel
curl https://listen.tudominio.net/healthz
```

La respuesta de comprobación debe incluir `"status":"ok"`. Sustituye el
hostname de ejemplo por el que configuraste en Cloudflare.

### Invitar usuarios

El alta pública requiere una invitación de un solo uso. El servidor no recibe
la contraseña de Navidrome; el token de cada usuario solo accede a sus propios
datos. Genera un código para cada persona:

```sh
cd "$SONARIS_LISTEN_PROJECT/listen-server"
"$HOME/sonaris-listen-venv/bin/python" -m app.cli create-invite --expires-in-days 7
```

Entrega el código de invitación por un canal privado. Solo se muestra una vez
y caduca en el plazo indicado. Si se filtra antes de usarse, revócalo con el ID
que imprimió el comando:

```sh
"$HOME/sonaris-listen-venv/bin/python" -m app.cli revoke-invite --invite-id "ID-DE-INVITACION"
```

La persona invitada inicia sesión en Navidrome en Sonaris KV, abre **Listen**,
introduce `https://listen.tudominio.net` y el código, y pulsa **Crear cuenta
con invitación**. Puede guardar el token en el dispositivo o copiarlo y
guardarlo ahora; el servidor solo almacena su hash. Las invitaciones son
individuales y no deben publicarse.

Si ya creaste manualmente la identidad del administrador con `create-user`,
no crees otra invitación para esa misma identidad. Emite un token adicional
para el usuario existente y conéctalo desde la opción **Probar y conectar**:

```sh
"$HOME/sonaris-listen-venv/bin/python" -m app.cli create-token \
  --user-id "ID-DEL-USUARIO" --label "Sonaris KV"
```

La base de datos de cada usuario permanece en el mismo SQLite del teléfono.
El límite de intentos de registro es por IP y los datos de escucha no se
comparten entre tokens. El servicio Termux no está dimensionado para una carga
ilimitada; invita solo a las personas que tu dispositivo pueda atender.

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
if [ -x "$PREFIX/var/service/sonaris-listen-tunnel/run" ]; then
  sv up sonaris-listen-tunnel
fi
```

Hazlo ejecutable con `chmod 700 ~/.termux/boot/start-sonaris-listen.sh`.
Android puede aplicar restricciones de batería; excluye Termux de la
optimización de batería si el fabricante lo permite. Termux:Boot no evita que
Android fuerce la detención de la aplicación.

## API v1

Todos los endpoints de usuario requieren `Authorization: Bearer <token>`.
`POST /api/v1/register` es la excepción: requiere un código de invitación de
un solo uso. El usuario se obtiene del token validado; no se acepta un
`user_id` para consultar ni escribir escuchas de otra persona.

| Método y ruta | Función |
| --- | --- |
| `GET /healthz` | Estado del proceso; no revela datos personales. |
| `POST /api/v1/register` | Consume una invitación y crea una cuenta y su token. |
| `GET /api/v1/me` | Identidad Navidrome asociada al token actual. |
| `POST /api/v1/scrobbles` | Registra un evento cualificado. |
| `GET /api/v1/me/history?period=this_month&limit=50&cursor=...` | Historial paginado. |
| `GET /api/v1/me/stats?period=all_time` | Totales y serie diaria. |
| `GET /api/v1/me/top/{tracks\|artists\|albums}?period=this_year&limit=10` | Rankings reales. |
| `GET /api/v1/me/activity?limit=20` | Actividad más reciente. |
| `GET /api/v1/me/wrapped/{year}` | Totales, rankings y agregados mensuales del año. |

El alta acepta `invite_code`, `navidrome_server`, `navidrome_username` y
`label`. El código se consume atómicamente; el token nuevo solo se devuelve
una vez y el servidor conserva su hash, no el token original.

La respuesta contiene `user_id` y `token`. Guarda el ID por si el administrador
necesita emitir otro token; el token original no se puede recuperar.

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
transacciones e índices; cada conexión usa `synchronous=FULL` y las
migraciones se ejecutan con Alembic. SQLite recupera el WAL tras un cierre
inesperado. Los backups se escriben primero como archivos temporales, se
verifica su integridad y solo después se publican con un cambio de nombre
atómico. No hay limpieza automática ni endpoint de borrado.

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
  "$HOME/storage/shared/SonarisListen/backups/listen-AAAAMMDDTHHMMSSffffffZ.sqlite3"
```

El servicio `sonaris-listen-backup`, instalado junto a la API, crea una copia
al iniciarse y repite cada 24 horas por defecto. Puedes cambiar el intervalo en
`env.sh` mediante `SONARIS_LISTEN_BACKUP_INTERVAL` (segundos). Comprueba de
vez en cuando el estado del servicio y restaura una copia de prueba. No se
eliminan backups automáticamente; tras verificar y copiar archivos a otro
dispositivo, gestiona manualmente el espacio de la carpeta de copias. Estas
copias contienen historial privado; el almacenamiento compartido de Android
puede no respetar permisos Unix. Esta estrategia protege frente a reinicios o
cortes inesperados, pero no frente a la pérdida o avería del teléfono: para
eso hace falta una copia adicional en otro dispositivo. Protege el teléfono y
cifra las copias cuando las traslades a otro medio.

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
