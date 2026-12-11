# Guía del repositorio (`carga-reportes-planos`)

Proyecto en Python (3.11+, empaquetado con `uv` y Docker) para cargar reportes planos de Excel del sector salud hacia **SQL Server** (`DB_DASHBOARD_DEV.dbo`, collation `Modern_Spanish_CI_AS`, ODBC Driver 18).

## Estructura principal

- `carga.py`: Motor genérico de carga para datasets mensuales por hoja (`emergencias` y `hospitalizaciones`). Incluye conexión (`get_connection`), verificación (`--test-connection`), normalización de textos sin perder ceros a la izquierda (`_normalize_text_value`), limpieza de tipos, inserción por lotes con `fast_executemany` (`BATCH_SIZE = 1000`), aislamiento de filas fallidas y exportación de errores a CSV (`salida/errores_carga.csv`).
- `configuraciones.py`: Definiciones `DatasetConfig` (`EMERGENCIAS`, `HOSPITALIZACIONES`) con columnas exactas del DDL, tipos (`int_columns`, `float_columns`, `date_columns`) y variables de entorno.
- `cargar_hospitalizaciones.py`: Entrypoint ligero que invoca `carga.main(dataset=HOSPITALIZACIONES)`.
- `cargar_teleinterconsultas.py`: Cargador dedicado para reportes planos de teleinterconsultas (con filas de metadatos superiores, parseo de `PACIENTE (EDAD)` a años/meses/días + `fecha_nacimiento`, separación de `DIAGNÓSTICO` multilínea a tabla hija y recarga completa transaccional con `TRUNCATE TABLE`). Utiliza el protocolo `PatientEnricher` (actualmente implementado por `JsonTeleinterconsultasEnricher` y abierto para futura integración con API RENIEC + caché `teleinterconsultas_pacientes`).
- `enriquecedor_teleinterconsultas.py`: Enriquecedor de atenciones de teleinterconsultas a partir de uno o varios archivos JSON de Teleatiendo (soporta archivo individual, carpeta, patrón glob como `input/Teleatiendo_*.json` o lista separada por comas) para poblar `sexo`, `fecha_nacimiento` exacta, `cod_renipress_consultante` e `ipress_consultante`.
- `input/`: Archivos Excel de entrada y DDLs de SQL Server (`emergencias_ddl.sql`, `hospitalizaciones_ddl.sql`, `teleinterconsultas_ddl.sql`). Se monta como solo lectura en Docker.
- `salida/`: Directorio de salida para `errores_carga.csv`.
- `tests/`: Pruebas unitarias (`unittest`) sin requerir controlador ODBC (`test_carga.py`, `test_teleinterconsultas.py`).

## Variables de entorno (`.env`)

Ver `.env.example`. Principales variables:
- Conexión: `DB_DRIVER`, `DB_SERVER`, `DB_DATABASE`, `DB_USERNAME`, `DB_PASSWORD`.
- Rutas de entrada: `EXCEL_PATH`, `EXCEL_PATH_HOSPITALIZACIONES`, `EXCEL_PATH_TELEINTERCONSULTAS`, `JSON_PATH_TELEINTERCONSULTAS`.
- Tablas destino: `DB_TABLE`, `DB_TABLE_HOSPITALIZACIONES`, `DB_TABLE_TELEINTERCONSULTAS`, `DB_TABLE_TELEINTERCONSULTAS_DIAGNOSTICOS`.
- Otros: `ANIO`, `DOCKER_UID`, `DOCKER_GID`, `ERROR_FILE`.

## Comandos frecuentes

```bash
# Construir imagen Docker
docker compose build

# Probar conexión a SQL Server (SELECT 1)
DOCKER_UID=$(id -u) DOCKER_GID=$(id -g) docker compose run --rm carga-emergencias --test-connection

# Ejecutar cargas
DOCKER_UID=$(id -u) DOCKER_GID=$(id -g) docker compose run --rm carga-emergencias
DOCKER_UID=$(id -u) DOCKER_GID=$(id -g) docker compose run --rm carga-hospitalizaciones --year 2026
DOCKER_UID=$(id -u) DOCKER_GID=$(id -g) docker compose run --rm carga-teleinterconsultas

# Pruebas unitarias (local con uv o dentro de Docker)
uv run python -m unittest discover -s tests -v
docker compose run --rm --entrypoint python carga-teleinterconsultas -m unittest discover -s tests -v
```

## Convenciones del proyecto

- **Idioma:** Código de dominio, comentarios, mensajes de CLI, documentación y commits en **español**.
- **Tipos en SQL Server:** Preservar ceros a la izquierda en documentos y códigos usando columnas `NVARCHAR` y `_normalize_text_value`. Convertir `NaN`/`NaT` a `None` real de Python antes de enviar a `pyodbc`.
- **Tablas volátiles (`teleinterconsultas`):** No agregar `FOREIGN KEY` entre cabecera y detalle para permitir `TRUNCATE TABLE` directo dentro de la transacción de recarga.
- **Docker:** Cualquier nuevo script Python en raíz debe agregarse al `COPY` de `Dockerfile` y, si corresponde, como servicio en `compose.yaml` (y en `compose.override.yaml.example`). No agregar redes locales/VPN (como `vpn_net`) directamente en `compose.yaml`; usar `compose.override.yaml` (ignorado en `.gitignore`) para sobrescrituras por entorno.
