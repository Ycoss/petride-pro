# laboratorio de concurrencia: muchos hilos hacen lo mismo al mismo tiempo
# uso: python concurrencia.py v1 10      redis, aceptar como en petride (con la carrera)
#      python concurrencia.py v2 10      redis, aceptar con lua
#      python concurrencia.py cobro 10   postgres, 10 cobros del mismo viaje
#      python concurrencia.py saldo 10   postgres, 10 viajes distintos con saldo para uno
import sys
import threading
import time

from psycopg import errors

from config import redis_conn as r
from models import Chofer, Mascota
import operacion as op
import pagos

MODO = sys.argv[1] if len(sys.argv) > 1 else "v2"
N = int(sys.argv[2]) if len(sys.argv) > 2 else 10


# arranca n hilos en el mismo instante y junta lo que regresa cada uno
def carrera(funcion, argumentos):
    salida = threading.Barrier(len(argumentos))
    resultados = []

    def correr(arg):
        r.ping()  # abre la conexion antes, para que todos salgan parejos
        salida.wait()
        try:
            resultados.append(funcion(arg))
        except Exception as e:
            resultados.append(type(e).__name__)

    hilos = [threading.Thread(target=correr, args=(a,)) for a in argumentos]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    return resultados


# asi era aceptar_viaje en petride: lee el estado y despues escribe
def aceptar_v1(folio, chofer):
    clave = op.clave(folio)
    if r.hget(clave, "estado") not in ("solicitado", "contraoferta"):
        return False
    if r.decr(f"petridepro:jaulas:{chofer.pk}") < 0:
        r.incr(f"petridepro:jaulas:{chofer.pk}")
        return False
    time.sleep(0.3)  # lo que tarda el celular del chofer entre ver la solicitud y confirmarla
    r.hset(clave, mapping={"estado": "en_curso", "chofer": chofer.nombre, "chofer_pk": chofer.pk})
    return True


def prueba_redis():
    choferes = [Chofer(nombre=f"Prueba {i}", vehiculo="-", zona="Centro", jaulas=1, usuario_id=0).save() for i in range(N)]
    for c in choferes:
        op.conectar_chofer(c)
    mascota = Mascota(nombre="Firulais", especie="perro", tamano="grande", peso_kg=30, dueno="Ana", dueno_id=0)
    folio = op.solicitar_viaje(mascota, "Veterinaria", 150)
    aceptar = aceptar_v1 if MODO == "v1" else op.aceptar_viaje

    resultados = carrera(lambda c: aceptar(folio, c), choferes)
    ocupadas = sum(1 - int(r.get(f"petridepro:jaulas:{c.pk}")) for c in choferes)
    print(f"modo {MODO}: {N} choferes aceptaron el folio {folio} al mismo tiempo")
    print(f"  les dijo 'aceptado' a: {resultados.count(True)}")
    print(f"  chofer guardado en la solicitud: {r.hget(op.clave(folio), 'chofer')}")
    print(f"  jaulas ocupadas: {ocupadas} (deberia ser 1)")

    for c in choferes:
        r.delete(f"petridepro:online:{c.pk}", f"petridepro:jaulas:{c.pk}")
        Chofer.delete(c.pk)
    r.delete(op.clave(folio))
    r.zrem(op.ACTIVAS, folio)


def prueba_postgres():
    marca = r.incr("petridepro:folio")  # los folios salen de redis, igual que en la app
    dueno = pagos.crear_usuario("Ana prueba", f"ana{marca}@prueba.mx", "dueno")
    chofer = pagos.crear_usuario("Carlos prueba", f"carlos{marca}@prueba.mx", "chofer")
    pagos.registrar_chofer(chofer, f"prueba{marca}", "Nissan NV200", "Centro", 3)

    if MODO == "cobro":
        pagos.recargar(dueno, 1000)
        resultados = carrera(lambda _: pagos.cobrar_viaje(marca, dueno, chofer, "Firulais", "Parque", 150), range(N))
        print(f"modo cobro: {N} cobros del folio {marca} al mismo tiempo")
        print(f"  cobrado: {resultados.count('cobrado')}  ya_cobrado: {resultados.count('ya_cobrado')}")
        print(f"  saldo final de Ana: {pagos.saldo(dueno)} (deberia ser 850.00)")
    else:
        pagos.recargar(dueno, 100)
        folios = [r.incr("petridepro:folio") for _ in range(N)]
        resultados = carrera(lambda f: pagos.cobrar_viaje(f, dueno, chofer, "Firulais", "Parque", 60), folios)
        print(f"modo saldo: {N} viajes de $60 al mismo tiempo, Ana solo tiene $100")
        print(f"  cobrados: {resultados.count('cobrado')}  rechazados por saldo: "
              f"{resultados.count(errors.CheckViolation.__name__)}")
        print(f"  saldo final de Ana: {pagos.saldo(dueno)} (deberia ser 40.00)")


if MODO in ("v1", "v2"):
    prueba_redis()
else:
    prueba_postgres()
