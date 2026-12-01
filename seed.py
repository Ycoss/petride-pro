# carga datos de prueba en las dos bases, solo si estan vacias o con --reset
# para borrar postgresql usa URL_ADMIN (el usuario app_web no puede borrar)
import os
import sys

import psycopg
from redis_om import Migrator

from config import redis_conn as r
from models import Chofer, Mascota
import operacion as op
import pagos

Migrator().run()

if Mascota.find().all() and "--reset" not in sys.argv:
    print("ya hay datos, para reiniciar usa: python seed.py --reset")
    sys.exit()

# limpiar datos anteriores (scan no bloquea a redis como keys)
for k in r.scan_iter("petridepro:*"):
    r.delete(k)
with psycopg.connect(os.getenv("URL_ADMIN")) as conn:
    conn.execute("TRUNCATE petride.movimientos, petride.viajes, petride.choferes, petride.billeteras, "
                 "petride.usuarios, petride.auditoria RESTART IDENTITY CASCADE")

# cuentas en postgresql
pagos.crear_usuario("PetRide", "plataforma@petride.mx", "plataforma")
ana = pagos.crear_usuario("Ana", "ana@correo.mx", "dueno")
luis = pagos.crear_usuario("Luis", "luis@correo.mx", "dueno")
sofia = pagos.crear_usuario("Sofía", "sofia@correo.mx", "dueno")
pagos.recargar(ana, 500)
pagos.recargar(luis, 300)
pagos.recargar(sofia, 80)

# mascotas en redis, ligadas a su dueño en postgresql
firulais = Mascota(nombre="Firulais", especie="perro", tamano="grande", peso_kg=32.5, dueno="Ana", dueno_id=ana).save()
Mascota(nombre="Michi", especie="gato", tamano="chico", peso_kg=4.2, dueno="Ana", dueno_id=ana).save()
Mascota(nombre="Rocky", especie="perro", tamano="mediano", peso_kg=12.0, dueno="Luis", dueno_id=luis).save()
copito = Mascota(nombre="Copito", especie="conejo", tamano="chico", peso_kg=1.8, dueno="Sofía", dueno_id=sofia).save()

# choferes en las dos bases
carlos = op.registrar_chofer("Carlos", "carlos@correo.mx", "Nissan NV200", "Centro", 3)
op.registrar_chofer("María", "maria@correo.mx", "Kia Soul", "Norte", 2)
op.registrar_chofer("Paola", "paola@correo.mx", "Honda Fit", "Sur", 1)

# un viaje completado (y cobrado) y una solicitud pendiente
op.conectar_chofer(carlos)
folio = op.solicitar_viaje(firulais, "Veterinaria Patitas", 150)
op.aceptar_viaje(folio, carlos)
op.completar_viaje(folio)
op.solicitar_viaje(copito, "Estética Canina", 90)

print("datos cargados en redis y postgresql")
