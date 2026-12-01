# PetRide Pro

Proyecto final de Bases de Datos Avanzadas. Es la evolución de [PetRide](https://github.com/Ycoss/petride) (segundo parcial): la app de viajes para mascotas ahora protege los viajes contra la concurrencia y suma PostgreSQL para cuentas, pagos y auditoría.

- Redis: lo que cambia todo el tiempo y dura poco (choferes en línea, solicitudes, jaulas libres).
- PostgreSQL: lo que no se puede perder (cuentas, billetera, cobros, historial y auditoría).

## Requerimientos

- Python 3.10+
- Base de datos en Redis Cloud (o Redis local)
- PostgreSQL 14+ (y `psql`)

## Instalación

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Poner en `.env` la URL de Redis y la de PostgreSQL (con el usuario `app_web`).

Crear la base no relacional (índices y contadores):

```bash
grep -v '^#' redis/01_crear_bd.redis | redis-cli -u "$REDIS_URL" --no-auth-warning
```

Crear la base relacional (con el usuario dueño de la base):

```bash
psql "$URL_ADMIN" -f sql/01_crear_bd.sql
psql "$URL_ADMIN" -f sql/02_funciones.sql
psql "$URL_ADMIN" -v clave_app='...' -v clave_reportes='...' -v clave_auditor='...' -f sql/03_roles.sql
```

## Ejecución

```bash
python seed.py
python app.py
```

`seed.py` solo carga datos si la base está vacía. Para borrar todo y volver a los datos de prueba:

```bash
python seed.py --reset
```

Versión web:

```bash
streamlit run web.py
```

## Archivos

- `config.py` conexión a Redis y PostgreSQL
- `pagos.py` cuentas, recargas y cobros (llama a las funciones de PostgreSQL)
- `sql/01_crear_bd.sql` tablas, restricciones, índices, vista y diccionario de datos
- `sql/02_funciones.sql` funciones de cobro y triggers de auditoría (PL/pgSQL)
- `sql/03_roles.sql` usuarios, roles y privilegios
- `sql/04_eficiencia.sql` misma consulta con y sin índice (EXPLAIN ANALYZE)
- `redis/01_crear_bd.redis` índices de búsqueda y contadores de Redis
- `redis/02_usuarios.acl` usuarios y permisos de Redis (ACL)
- `respaldo.py` respaldo de las dos bases con manifiesto y sha256
- `restaurar.py` restaura un respaldo y verifica los conteos
- `models.py` modelos Mascota, Chofer y Viaje (redis-om)
- `operacion.py` choferes en línea, solicitudes y viajes (Lua y WATCH)
- `concurrencia.py` laboratorio: muchos hilos hacen la misma operación al mismo tiempo
- `app.py` menú en terminal
- `web.py` interfaz web
- `seed.py` datos iniciales

## Claves

| Clave | Tipo | TTL |
|---|---|---|
| `petridepro:mascota:<pk>` | hash | - |
| `petridepro:chofer:<pk>` | hash | - |
| `petridepro:viaje:<pk>` | hash | - |
| `petridepro:online:<pk>` | string | 60 s |
| `petridepro:jaulas:<pk>` | string | - |
| `petridepro:folio` | string | - |
| `petridepro:solicitud:<folio>` | hash | 120 s / 2 h |
| `petridepro:activas` | sorted set | - |
| `petridepro:completados` | string | - |

`petridepro:activas` guarda los folios vivos con su hora de expiración, así el panel ya no recorre todos los folios de la historia.

## PostgreSQL

| Tabla | Qué guarda |
|---|---|
| `usuarios` | dueños, choferes y la cuenta de la plataforma |
| `billeteras` | saldo de cada usuario, `CHECK (saldo >= 0)` |
| `choferes` | vehículo, zona y jaulas; `redis_pk` liga con Redis |
| `viajes` | historial cobrado; el folio (de Redis) es la llave primaria |
| `movimientos` | recargas, cobros, pagos y comisiones; un cobro suma cero |
| `auditoria` | quién cambió qué, desde qué IP y cuándo (trigger) |

La app no puede cambiar saldos directo: solo llama `recargar()` y `cobrar_viaje()`. El dueño paga la tarifa, el chofer recibe el 85 % y la plataforma el 15 %.

| Usuario | Rol | Puede |
|---|---|---|
| `app_web` | `pr_app` | leer, dar de alta usuarios y choferes, recargar y cobrar con las funciones |
| `reportes` | `pr_reportes` | leer `resumen_choferes` y `viajes` (sin correos ni saldos) |
| `auditor` | `pr_auditor` | leer `auditoria` |

## Concurrencia

En PetRide, `aceptar_viaje` leía el estado de la solicitud y después lo cambiaba en otro paso. Si dos choferes aceptaban al mismo tiempo, los dos leían `solicitado` y los dos se quedaban con el viaje (y uno perdía una jaula para siempre).

| Operación | Cómo se protege |
|---|---|
| Aceptar viaje | Script Lua: revisa el estado, resta la jaula y asigna el chofer en un solo paso atómico |
| Completar viaje | Script Lua: solo el primero que completa guarda el historial y regresa la jaula |
| Contraoferta | WATCH + MULTI/EXEC: si otro cambió la solicitud antes, no se aplica |
| Solicitar viaje | MULTI/EXEC: HSET, EXPIRE y ZADD entran juntos |
| Cobrar viaje (PostgreSQL) | `FOR UPDATE` sobre las billeteras en el mismo orden (sin deadlock) y el folio como llave primaria: un viaje no se cobra dos veces |
| Saldo (PostgreSQL) | `CHECK (saldo >= 0)` y validación dentro de la misma transacción bloqueada |

Probarlo:

```bash
python concurrencia.py v1 10   # como en PetRide: los 10 choferes reciben "aceptado"
python concurrencia.py v2 10   # con Lua: solo uno gana el viaje
python concurrencia.py cobro 10   # 10 cobros del mismo viaje: se cobra una vez
python concurrencia.py saldo 10   # 10 viajes de $60 con $100 de saldo: pasa uno
```

## Usuarios de Redis

En Redis Cloud se crean en Data Access (Redis ACLs, Roles y Users). En un Redis propio se usa `redis/02_usuarios.acl`.

| Usuario | Regla | Puede |
|---|---|---|
| `app_petridepro` | `+@all -@dangerous ~petridepro:*` | todo en sus claves, sin `FLUSHALL`, `KEYS` ni `CONFIG`; no ve las claves de PetRide |
| `reportes_petridepro` | `+@read ~petridepro:*` | solo leer |

## Respaldo

```bash
python respaldo.py      # pg_dump de postgresql + DUMP de cada clave petridepro:* de redis
python restaurar.py     # restaura el más reciente y compara los conteos
```

Cada respaldo queda en `respaldos/<fecha>/` con un `manifiesto.json` (conteos y sha256). Se guardan los últimos 7. Si se define `RESPALDO_REMOTO` (por ejemplo una carpeta de Google Drive) también se copia ahí. Además Neon permite restaurar a cualquier punto de las últimas 6 horas.

## Versión web en Streamlit Cloud

En *Manage app → Settings → Secrets*:

```toml
REDIS_URL = "redis://app_petridepro:<clave>@<host>:<puerto>"
DATABASE_URL = "postgresql://app_web:<clave>@<host>/petride?sslmode=require"
URL_REPORTES = "postgresql://reportes:<clave>@<host>/petride?sslmode=require"
URL_AUDITOR = "postgresql://auditor:<clave>@<host>/petride?sslmode=require"
REDIS_URL_REPORTES = "redis://reportes_petridepro:<clave>@<host>:<puerto>"
```

## Nota sobre redis-om

En redis-om 1.2 el índice se activa con `index=True` en la clase (`class Mascota(HashModel, index=True)`). Si se pone `index = True` dentro de `Meta`, la librería no lo lee y `.find()` falla con `RedisModelError` (en `redis_om/model/model.py` se toma de `kwargs.get("index")`).

## Comandos en la terminal

Requiere `redis-cli` (en Mac: `brew install redis`). La contraseña no se escribe: se toma del `.env`.

```bash
source .env
redis-cli -u "$REDIS_URL" --no-auth-warning
```

Dentro de `redis-cli`:

```
PING                                       # responde PONG si hay conexión
SCAN 0 MATCH petridepro:* COUNT 100        # lista las claves del proyecto
HGETALL petridepro:solicitud:<folio>       # ver una solicitud de viaje
ZRANGE petridepro:activas 0 -1 WITHSCORES  # folios activos y cuándo expiran
GET petridepro:jaulas:<pk>                 # jaulas libres del chofer
TTL petridepro:solicitud:<folio>           # segundos que le quedan
EXIT
```
