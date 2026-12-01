# laboratorio de concurrencia: n choferes aceptan el mismo viaje al mismo tiempo
# uso: python concurrencia.py v1   (como en petride, con la carrera)
#      python concurrencia.py v2   (con lua)
import sys
import threading
import time

from config import redis_conn as r
from models import Chofer, Mascota
import operacion as op

MODO = sys.argv[1] if len(sys.argv) > 1 else "v2"
N = int(sys.argv[2]) if len(sys.argv) > 2 else 10


# asi era aceptar_viaje en petride: lee el estado y despues escribe
def aceptar_v1(folio, chofer):
    clave = op.clave(folio)
    estado = r.hget(clave, "estado")
    if estado not in ("solicitado", "contraoferta"):
        return False
    if r.decr(f"petridepro:jaulas:{chofer.pk}") < 0:
        r.incr(f"petridepro:jaulas:{chofer.pk}")
        return False
    time.sleep(0.01)  # la latencia de red hace mas grande la ventana
    r.hset(clave, mapping={"estado": "en_curso", "chofer": chofer.nombre, "chofer_pk": chofer.pk})
    return True


choferes = [Chofer(nombre=f"Prueba {i}", vehiculo="-", zona="Centro", jaulas=1).save() for i in range(N)]
for c in choferes:
    op.conectar_chofer(c)
mascota = Mascota(nombre="Firulais", especie="perro", tamano="grande", peso_kg=30, dueno="Ana")
folio = op.solicitar_viaje(mascota, "Veterinaria", 150)

aceptar = aceptar_v1 if MODO == "v1" else lambda f, c: op.aceptar_viaje(f, c)
salida = threading.Barrier(N)
ganadores = []


def chofer_acepta(c):
    salida.wait()  # todos arrancan al mismo tiempo
    if aceptar(folio, c):
        ganadores.append(c.nombre)


hilos = [threading.Thread(target=chofer_acepta, args=(c,)) for c in choferes]
for h in hilos:
    h.start()
for h in hilos:
    h.join()

jaulas_ocupadas = sum(1 - int(r.get(f"petridepro:jaulas:{c.pk}")) for c in choferes)
print(f"modo {MODO}: {N} choferes aceptaron el folio {folio} al mismo tiempo")
print(f"  les dijo 'aceptado' a: {len(ganadores)}  {ganadores}")
print(f"  chofer guardado en la solicitud: {r.hget(op.clave(folio), 'chofer')}")
print(f"  jaulas ocupadas: {jaulas_ocupadas} (deberia ser 1)")

# limpiar lo que creo la prueba
for c in choferes:
    r.delete(f"petridepro:online:{c.pk}", f"petridepro:jaulas:{c.pk}")
    Chofer.delete(c.pk)
r.delete(op.clave(folio))
r.zrem(op.ACTIVAS, folio)
