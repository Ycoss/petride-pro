# viajes en tiempo real: lua y watch para que dos choferes no tomen el mismo viaje
import time

import redis

from config import redis_conn as r
from models import Viaje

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

COMPLETAR = r.register_script("""
if redis.call('HGET', KEYS[1], 'estado') ~= 'en_curso' then return {} end
local datos = redis.call('HGETALL', KEYS[1])
redis.call('INCR', 'petridepro:jaulas:' .. redis.call('HGET', KEYS[1], 'chofer_pk'))
redis.call('INCR', KEYS[2])
redis.call('DEL', KEYS[1])
redis.call('ZREM', KEYS[3], ARGV[1])
return datos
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


def completar_viaje(folio):
    plano = COMPLETAR(keys=[clave(folio), "petridepro:completados", ACTIVAS], args=[folio])
    if not plano:
        print("Solo se puede completar un viaje aceptado.")
        return False
    datos = dict(zip(plano[::2], plano[1::2]))
    Viaje(folio=folio, mascota=datos["mascota"], chofer=datos["chofer"],
          destino=datos["destino"], tarifa=datos["tarifa"]).save()
    return True
