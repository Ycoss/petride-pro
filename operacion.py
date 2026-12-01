# viajes en tiempo real: lua y watch para que dos choferes no tomen el mismo viaje
import time

import redis
from psycopg import errors

from config import redis_conn as r
from models import Chofer
import pagos

TTL_CHOFER = 60
TTL_SOLICITUD = 120
TTL_EN_CURSO = 7200
ACTIVAS = "petridepro:activas"  # sorted set: folio -> momento en que expira

# lua corre completo sin que nadie se meta en medio (atomico)
ACEPTAR = r.register_script("""
local estado = redis.call('HGET', KEYS[1], 'estado')
if estado ~= 'solicitado' and estado ~= 'contraoferta' then return 0 end
if estado == 'contraoferta' and redis.call('HGET', KEYS[1], 'chofer_pk') ~= ARGV[2] then return 0 end
if tonumber(redis.call('GET', KEYS[2]) or '0') <= 0 then return -1 end
redis.call('DECR', KEYS[2])
if estado == 'contraoferta' then
  redis.call('HSET', KEYS[1], 'tarifa', redis.call('HGET', KEYS[1], 'contraoferta'))
end
redis.call('HSET', KEYS[1], 'estado', 'en_curso', 'chofer', ARGV[1], 'chofer_pk', ARGV[2])
redis.call('EXPIRE', KEYS[1], ARGV[3])
redis.call('ZADD', KEYS[3], ARGV[4], ARGV[5])
return 1
""")

# solo el primero que completa regresa la jaula y borra la solicitud
COMPLETAR = r.register_script("""
if redis.call('HGET', KEYS[1], 'estado') ~= 'en_curso' then return 0 end
if redis.call('HGET', KEYS[1], 'chofer_pk') ~= ARGV[2] then return 0 end
redis.call('INCR', KEYS[4])
redis.call('INCR', KEYS[2])
redis.call('DEL', KEYS[1])
redis.call('ZREM', KEYS[3], ARGV[1])
return 1
""")


def clave(folio):
    return f"petridepro:solicitud:{folio}"


def conectar_chofer(chofer):
    r.set(f"petridepro:online:{chofer.pk}", chofer.zona, ex=TTL_CHOFER)
    r.setnx(f"petridepro:jaulas:{chofer.pk}", chofer.jaulas)


def esta_en_linea(chofer):
    return r.exists(f"petridepro:online:{chofer.pk}") == 1


def solicitar_viaje(mascota, destino, oferta):
    folio = r.incr("petridepro:folio")
    # multi/exec: las tres escrituras entran juntas
    with r.pipeline() as p:
        p.hset(clave(folio), mapping={"folio": folio, "estado": "solicitado", "mascota": mascota.nombre,
                                      "dueno": mascota.dueno, "dueno_id": mascota.dueno_id,
                                      "destino": destino, "tarifa": oferta})
        p.expire(clave(folio), TTL_SOLICITUD)
        p.zadd(ACTIVAS, {folio: time.time() + TTL_SOLICITUD})
        p.execute()
    return folio


# solo lee las activas, no todos los folios de la historia
def ver_solicitudes():
    r.zremrangebyscore(ACTIVAS, "-inf", time.time())
    folios = r.zrange(ACTIVAS, 0, -1)
    with r.pipeline(transaction=False) as p:
        for folio in folios:
            p.hgetall(clave(folio))
        return [datos for datos in p.execute() if datos]


# watch: si otro cambia la solicitud antes del exec, no se aplica nada
def cambiar_estado(folio, de, a, extra=None):
    with r.pipeline() as p:
        try:
            p.watch(clave(folio))
            if p.hget(clave(folio), "estado") != de:
                return False
            p.multi()
            p.hset(clave(folio), mapping={"estado": a, **(extra or {})})
            p.execute()
            return True
        except redis.WatchError:
            return False


# el chofer propone otro precio y el dueño decide
def contraofertar(folio, chofer, monto):
    if not cambiar_estado(folio, "solicitado", "contraoferta",
                          {"contraoferta": monto, "chofer": chofer.nombre, "chofer_pk": chofer.pk}):
        print("La solicitud ya cambió, no se mandó la contraoferta.")
        return False
    return True


def rechazar_contraoferta(folio):
    return cambiar_estado(folio, "contraoferta", "solicitado")


def aceptar_viaje(folio, chofer):
    resultado = ACEPTAR(keys=[clave(folio), f"petridepro:jaulas:{chofer.pk}", ACTIVAS],
                        args=[chofer.nombre, chofer.pk, TTL_EN_CURSO, time.time() + TTL_EN_CURSO, folio])
    if resultado == 0:
        print("La solicitud ya expiró o ya fue tomada.")
    elif resultado == -1:
        print("El chofer no tiene jaulas libres.")
    return resultado == 1


# saga entre las dos bases:
# 1. postgresql cobra (es la fuente de verdad del dinero; si el folio ya se cobro no cobra otra vez)
# 2. redis libera la jaula y borra la solicitud con lua (solo una vez)
# si el paso 2 falla, se puede volver a completar: el cobro no se repite y el ttl limpia la solicitud
def completar_viaje(folio):
    datos = r.hgetall(clave(folio))
    if datos.get("estado") != "en_curso":
        print("Solo se puede completar un viaje aceptado.")
        return False
    chofer = Chofer.get(datos["chofer_pk"])
    try:
        pagos.cobrar_viaje(int(folio), int(datos["dueno_id"]), chofer.usuario_id,
                           datos["mascota"], datos["destino"], datos["tarifa"])
    except errors.CheckViolation:
        print("El dueño no tiene saldo suficiente: recarga su billetera y vuelve a completar.")
        return False
    if not COMPLETAR(keys=[clave(folio), "petridepro:completados", ACTIVAS, f"petridepro:jaulas:{chofer.pk}"],
                     args=[folio, chofer.pk]):
        print("El viaje ya se habia completado.")
        return False
    return True


# alta de chofer en las dos bases: primero postgresql (cuenta y billetera), luego redis
def registrar_chofer(nombre, email, vehiculo, zona, jaulas):
    usuario_id = pagos.crear_usuario(nombre, email, "chofer")
    chofer = Chofer(nombre=nombre, vehiculo=vehiculo, zona=zona, jaulas=jaulas, usuario_id=usuario_id)
    pagos.registrar_chofer(usuario_id, chofer.pk, vehiculo, zona, jaulas)
    return chofer.save()
