# cuentas y cobros en postgresql (la app solo llama funciones, no toca saldos directo)
import time
from decimal import Decimal

from psycopg import errors

from config import conectar_pg


# si postgres elige esta transaccion como victima de un deadlock, se reintenta
def con_reintento(funcion, intentos=3):
    for intento in range(intentos):
        try:
            return funcion()
        except (errors.DeadlockDetected, errors.SerializationFailure):
            if intento == intentos - 1:
                raise
            time.sleep(0.05 * (intento + 1))


def crear_usuario(nombre, email, tipo):
    with conectar_pg() as conn:
        return conn.execute("INSERT INTO usuarios (nombre, email, tipo) VALUES (%s, %s, %s) RETURNING id",
                            (nombre, email, tipo)).fetchone()[0]


def registrar_chofer(usuario_id, redis_pk, vehiculo, zona, jaulas):
    with conectar_pg() as conn:
        conn.execute("INSERT INTO choferes (usuario_id, redis_pk, vehiculo, zona, jaulas) VALUES (%s, %s, %s, %s, %s)",
                     (usuario_id, redis_pk, vehiculo, zona, jaulas))


def recargar(usuario_id, monto):
    with conectar_pg() as conn:
        return conn.execute("SELECT recargar(%s, %s)", (usuario_id, Decimal(str(monto)))).fetchone()[0]


def saldo(usuario_id):
    with conectar_pg() as conn:
        fila = conn.execute("SELECT saldo FROM billeteras WHERE usuario_id = %s", (usuario_id,)).fetchone()
        return fila[0] if fila else None


# regresa 'cobrado' o 'ya_cobrado'; si no alcanza el saldo lanza CheckViolation
def cobrar_viaje(folio, dueno_id, chofer_id, mascota, destino, tarifa):
    def cobrar():
        with conectar_pg() as conn:
            return conn.execute("SELECT cobrar_viaje(%s, %s, %s, %s, %s, %s)",
                                (folio, dueno_id, chofer_id, mascota, destino, Decimal(str(tarifa)))).fetchone()[0]
    return con_reintento(cobrar)


def estado_de_cuenta(usuario_id):
    with conectar_pg() as conn:
        return conn.execute("SELECT * FROM estado_de_cuenta(%s)", (usuario_id,)).fetchall()


def duenos():
    with conectar_pg() as conn:
        return conn.execute("SELECT u.id, u.nombre, b.saldo FROM usuarios u JOIN billeteras b ON b.usuario_id = u.id "
                            "WHERE u.tipo = 'dueno' ORDER BY u.nombre").fetchall()


def billeteras():
    with conectar_pg() as conn:
        return conn.execute("SELECT u.id, u.nombre, u.tipo, b.saldo FROM usuarios u "
                            "JOIN billeteras b ON b.usuario_id = u.id ORDER BY u.tipo, u.nombre").fetchall()


def viajes(limite=50):
    with conectar_pg() as conn:
        return conn.execute("SELECT v.folio, v.mascota, d.nombre AS dueno, c.nombre AS chofer, v.destino, v.tarifa, "
                            "v.comision, v.completado_en FROM viajes v JOIN usuarios d ON d.id = v.dueno_id "
                            "JOIN usuarios c ON c.id = v.chofer_id ORDER BY v.completado_en DESC LIMIT %s",
                            (limite,)).fetchall()


def resumen_choferes():
    with conectar_pg() as conn:
        return conn.execute("SELECT nombre, zona, viajes, ganado FROM resumen_choferes ORDER BY ganado DESC").fetchall()
