# cuentas y cobros en postgresql (la app solo llama funciones, no toca saldos directo)
import time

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
        return conn.execute("SELECT recargar(%s, %s)", (usuario_id, monto)).fetchone()[0]


def saldo(usuario_id):
    with conectar_pg() as conn:
        fila = conn.execute("SELECT saldo FROM billeteras WHERE usuario_id = %s", (usuario_id,)).fetchone()
        return fila[0] if fila else None


# regresa 'cobrado' o 'ya_cobrado'; si no alcanza el saldo lanza CheckViolation
def cobrar_viaje(folio, dueno_id, chofer_id, mascota, destino, tarifa):
    def cobrar():
        with conectar_pg() as conn:
            return conn.execute("SELECT cobrar_viaje(%s, %s, %s, %s, %s, %s)",
                                (folio, dueno_id, chofer_id, mascota, destino, tarifa)).fetchone()[0]
    return con_reintento(cobrar)


def estado_de_cuenta(usuario_id):
    with conectar_pg() as conn:
        return conn.execute("SELECT * FROM estado_de_cuenta(%s)", (usuario_id,)).fetchall()
