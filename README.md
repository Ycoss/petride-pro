# PetRide Pro

Proyecto final de Bases de Datos Avanzadas. Es la evolución de [PetRide](https://github.com/Ycoss/petride) (segundo parcial): la app de viajes para mascotas ahora protege los viajes contra la concurrencia y va a sumar PostgreSQL para cuentas, pagos y auditoría.

- Redis: lo que cambia todo el tiempo y dura poco (choferes en línea, solicitudes, jaulas libres).
- PostgreSQL (en construcción): lo que no se puede perder (cuentas, billetera, cobros, historial).

## Requerimientos

- Python 3.10+
- Base de datos en Redis Cloud (o Redis local)

## Instalación

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Poner en `.env` la URL de conexión de Redis.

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

- `config.py` conexión a Redis
- `models.py` modelos Mascota, Chofer y Viaje (redis-om)
- `operacion.py` choferes en línea, solicitudes y viajes (Lua y WATCH)
- `concurrencia.py` laboratorio: muchos choferes aceptan el mismo viaje al mismo tiempo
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

## Concurrencia

En PetRide, `aceptar_viaje` leía el estado de la solicitud y después lo cambiaba en otro paso. Si dos choferes aceptaban al mismo tiempo, los dos leían `solicitado` y los dos se quedaban con el viaje (y uno perdía una jaula para siempre).

| Operación | Cómo se protege |
|---|---|
| Aceptar viaje | Script Lua: revisa el estado, resta la jaula y asigna el chofer en un solo paso atómico |
| Completar viaje | Script Lua: solo el primero que completa guarda el historial y regresa la jaula |
| Contraoferta | WATCH + MULTI/EXEC: si otro cambió la solicitud antes, no se aplica |
| Solicitar viaje | MULTI/EXEC: HSET, EXPIRE y ZADD entran juntos |

Probarlo:

```bash
python concurrencia.py v1 10   # como en PetRide: los 10 choferes reciben "aceptado"
python concurrencia.py v2 10   # con Lua: solo uno gana el viaje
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
