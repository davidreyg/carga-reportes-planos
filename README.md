# Carga Emergencias

## Preparar la configuración

Se requiere Docker con Docker Compose. El controlador ODBC de SQL Server se instala dentro de la imagen; no es necesario instalarlo en el equipo.

```bash
cp .env.example .env
```

Completa en `.env` los datos de conexión. Los archivos de Excel y los DDL se guardan en `input/`. `EXCEL_PATH` permite cambiar el archivo de emergencias y `EXCEL_PATH_HOSPITALIZACIONES` el de hospitalizaciones. Si SQL Server corre en el mismo equipo Linux que Docker, usa `host.docker.internal,1433` como `DB_SERVER`; si está en otra máquina, usa su dirección y puerto.

### Red externa / VPN (opcional)

Si ejecutas los contenedores en un entorno donde necesitas conectarte a través de una red Docker externa (por ejemplo, `vpn_net` para acceder a SQL Server mediante VPN desde casa), crea un archivo local `compose.override.yaml` a partir de la plantilla:

```bash
cp compose.override.yaml.example compose.override.yaml
```

Docker Compose detecta y fusiona `compose.override.yaml` automáticamente sobre `compose.yaml` sin cambiar ningún comando. Este archivo está listado en `.gitignore` para no afectar entornos que no usan esa red (como la oficina).

## Construir y ejecutar

```bash
docker compose build
DOCKER_UID=$(id -u) DOCKER_GID=$(id -g) docker compose run --rm carga-emergencias
```

El servicio `carga-emergencias` procesa emergencias y `carga-hospitalizaciones` procesa egresos/hospitalizaciones. El año se toma de `ANIO` en `.env`; también se puede sobrescribir:

```bash
DOCKER_UID=$(id -u) DOCKER_GID=$(id -g) docker compose run --rm carga-emergencias --year 2027
```

Para procesar egresos/hospitalizaciones:

```bash
DOCKER_UID=$(id -u) DOCKER_GID=$(id -g) docker compose run --rm carga-hospitalizaciones --year 2026
```

Para procesar teleinterconsultas (trunca y recarga `dbo.teleinterconsultas` y `dbo.teleinterconsultas_diagnosticos`). Si existen archivos que coincidan con `input/Teleatiendo_*.json` (o la ruta, patrón glob, carpeta o lista separada por comas definida en `JSON_PATH_TELEINTERCONSULTAS`), enriquece automáticamente `sexo`, `fecha_nacimiento` exacta, `cod_renipress_consultante` e `ipress_consultante`:

```bash
DOCKER_UID=$(id -u) DOCKER_GID=$(id -g) docker compose run --rm carga-teleinterconsultas
```

También puedes indicar uno o varios archivos JSON, un patrón glob o desactivar el enriquecimiento:

```bash
DOCKER_UID=$(id -u) DOCKER_GID=$(id -g) docker compose run --rm carga-teleinterconsultas --json "input/Teleatiendo_*.json"
DOCKER_UID=$(id -u) DOCKER_GID=$(id -g) docker compose run --rm carga-teleinterconsultas --json input/Teleatiendo_1.json input/Teleatiendo_2.json
DOCKER_UID=$(id -u) DOCKER_GID=$(id -g) docker compose run --rm carga-teleinterconsultas --no-json
```

Si `ANIO` no está configurado y no se pasa `--year`, el programa lo solicita en consola. El mes se obtiene del nombre inicial de cada hoja (por ejemplo, `ENERO - 4285`), y sus valores prevalecen sobre las columnas `mes` y `anio` que ya existan en el Excel.

Para comprobar la conexión sin insertar registros:

```bash
DOCKER_UID=$(id -u) DOCKER_GID=$(id -g) docker compose run --rm carga-emergencias --test-connection
```

La prueba ejecuta `SELECT 1`; informa el resultado y termina con un código de error si no logra conectarse.

Para cargar solo algunas hojas, pasa sus nombres exactos entre comillas:

```bash
DOCKER_UID=$(id -u) DOCKER_GID=$(id -g) docker compose run --rm carga-emergencias --sheets "ENERO - 4285" "MARZO-4389"
```

La selección de hojas también está disponible para hospitalizaciones:

```bash
DOCKER_UID=$(id -u) DOCKER_GID=$(id -g) docker compose run --rm carga-hospitalizaciones --sheets "ENERO - 250" "MARZO-292"
```

Sin `--sheets` se procesan todas las hojas. Si se indica un nombre que no existe, el programa muestra las hojas disponibles y no inicia la carga.

Cada fila fallida muestra en consola su hoja, número de fila en el Excel y motivo. El detalle también se conserva en `salida/errores_carga.csv`. En Linux se pasan el UID y GID locales para que los archivos generados queden bajo tu usuario.

Los valores fuera del rango de una columna SQL Server `int` se omiten de la inserción y se registran como filas fallidas.

Para ejecutar las pruebas unitarias sin el controlador ODBC:

```bash
uv run python -m unittest discover -s tests
```
