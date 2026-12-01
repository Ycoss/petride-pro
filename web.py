# version web: administra redis (tiempo real) y postgresql (cuentas y cobros)
import io
import os
import time
from contextlib import redirect_stdout
from datetime import datetime
from decimal import Decimal

import psycopg
import redis
import streamlit as st
from psycopg import errors
from redis_om import Migrator

import operacion as op
import pagos
from config import conectar_pg, redis_conn as r
from models import Chofer, Mascota

st.set_page_config(page_title="PetRide Pro", page_icon=":material/pets:", layout="wide")
ESPECIES = ["perro", "gato", "ave", "conejo", "otro"]


@st.cache_resource
def preparar_indices():
    Migrator().run()
    return True


preparar_indices()


def avisar(funcion, *args, exito=""):
    salida = io.StringIO()
    with redirect_stdout(salida):
        ok = funcion(*args)
    if ok:
        st.session_state["aviso"] = exito
        st.rerun()
    st.warning(salida.getvalue().strip())


def tabla(filas, columnas):
    simple = (int, float, str, Decimal, datetime, type(None))
    st.dataframe([{c: v if isinstance(v, simple) else str(v) for c, v in zip(columnas, f)} for f in filas],
                 hide_index=True, width="stretch")


st.title(":material/pets: PetRide Pro")
st.caption("Redis Cloud: " + ("conectado" if r.ping() else "sin conexión") + " · PostgreSQL (Neon): conectado")
if "aviso" in st.session_state:
    st.success(st.session_state.pop("aviso"))

(inicio, mascotas_tab, choferes_tab, viajes_tab, billeteras_tab, reportes_tab, seguridad_tab,
 conexion_tab) = st.tabs([":material/monitoring: En vivo", ":material/pets: Mascotas", ":material/local_taxi: Choferes",
                          ":material/route: Viajes", ":material/account_balance_wallet: Billeteras",
                          ":material/receipt_long: Reportes", ":material/shield: Seguridad", ":material/lan: Conexión"])

# se refresca cada 5 s
with inicio:
    @st.fragment(run_every=5)
    def panel():
        en_linea = [c for c in Chofer.find().all() if op.esta_en_linea(c)]
        solicitudes = op.ver_solicitudes()
        a, b, c = st.columns(3)
        a.metric("Choferes en línea", len(en_linea))
        b.metric("Solicitudes activas", len(solicitudes))
        c.metric("Viajes completados", r.get("petridepro:completados") or 0)
        izq, der = st.columns(2)
        izq.subheader(":material/person_pin_circle: Choferes en línea")
        izq.dataframe([{"Chofer": ch.nombre, "Zona": ch.zona,
                        "Jaulas libres": int(r.get(f"petridepro:jaulas:{ch.pk}") or 0),
                        "TTL (s)": r.ttl(f"petridepro:online:{ch.pk}")} for ch in en_linea],
                      hide_index=True, width="stretch")
        der.subheader(":material/pending_actions: Solicitudes activas")
        der.dataframe([{**s, "TTL (s)": r.ttl(op.clave(s["folio"]))} for s in solicitudes],
                      hide_index=True, width="stretch")

    panel()

# crud de mascotas (redis)
with mascotas_tab:
    mascotas = Mascota.find().all()
    st.dataframe([m.model_dump() for m in mascotas], hide_index=True, width="stretch")
    crear, editar, buscar = st.columns(3)
    with crear.form("crear", clear_on_submit=True):
        st.markdown("**:material/add: Registrar mascota**")
        nombre = st.text_input("Nombre")
        especie = st.selectbox("Especie", ESPECIES)
        tamano = st.selectbox("Tamaño", ["chico", "mediano", "grande"])
        peso = st.number_input("Peso (kg)", min_value=0.0, step=0.5)
        dueno = st.selectbox("Dueño", pagos.duenos(), format_func=lambda d: d[1])
        if st.form_submit_button("Guardar") and nombre and dueno:
            Mascota(nombre=nombre, especie=especie, tamano=tamano, peso_kg=peso,
                    dueno=dueno[1], dueno_id=dueno[0]).save()
            st.session_state["aviso"] = f"{nombre} registrada."
            st.rerun()
    with editar:
        st.markdown("**:material/edit: Actualizar o eliminar**")
        if mascotas:
            m = st.selectbox("Mascota", mascotas, format_func=lambda x: f"{x.nombre} ({x.dueno})")
            nuevo_peso = st.number_input("Peso (kg)", value=float(m.peso_kg), step=0.5, key=m.pk)
            if st.button("Actualizar peso"):
                m.peso_kg = nuevo_peso
                m.save()
                st.rerun()
            if st.button("Eliminar", type="primary"):
                Mascota.delete(m.pk)
                st.rerun()
    with buscar:
        st.markdown("**:material/search: Buscar por especie**")
        especie = st.selectbox("Especie", ESPECIES, key="buscar")
        for m in Mascota.find(Mascota.especie == especie).all():
            st.write(f"- {m.nombre} ({m.peso_kg} kg) · {m.dueno}")

# choferes (postgresql + redis)
with choferes_tab:
    choferes = Chofer.find().all()
    st.dataframe([{"En línea": "sí" if op.esta_en_linea(c) else "no", "Nombre": c.nombre, "Vehículo": c.vehiculo,
                   "Zona": c.zona, "Jaulas": c.jaulas, "Usuario PG": c.usuario_id} for c in choferes],
                 hide_index=True, width="stretch")
    conectar, alta = st.columns(2)
    with conectar:
        st.markdown("**:material/wifi: Conectar chofer**")
        if choferes:
            chofer = st.selectbox("Chofer", choferes, format_func=lambda c: c.nombre)
            if st.button(f"Conectar por {op.TTL_CHOFER} s"):
                op.conectar_chofer(chofer)
                st.session_state["aviso"] = f"{chofer.nombre} en línea por {op.TTL_CHOFER} s."
                st.rerun()
    with alta.form("alta_chofer", clear_on_submit=True):
        st.markdown("**:material/person_add: Registrar chofer** (cuenta en PostgreSQL y perfil en Redis)")
        nombre = st.text_input("Nombre")
        email = st.text_input("Correo")
        vehiculo = st.text_input("Vehículo")
        zona = st.selectbox("Zona", ["Centro", "Norte", "Sur", "Oriente", "Poniente"])
        jaulas = st.number_input("Jaulas", min_value=1, max_value=6, value=2)
        if st.form_submit_button("Registrar") and nombre and email and vehiculo:
            try:
                op.registrar_chofer(nombre, email, vehiculo, zona, int(jaulas))
                st.session_state["aviso"] = f"{nombre} registrado en las dos bases."
                st.rerun()
            except errors.UniqueViolation:
                st.error("Ese correo ya está registrado.")

# viajes (redis, y al completar cobra en postgresql)
with viajes_tab:
    solicitar, aceptar, completar = st.columns(3)
    with solicitar.form("solicitar", clear_on_submit=True):
        st.markdown("**:material/add_location: Solicitar viaje**")
        mascota = st.selectbox("Mascota", Mascota.find().all(), format_func=lambda m: f"{m.nombre} ({m.dueno})")
        destino = st.text_input("Destino")
        oferta = st.number_input("Cuánto ofreces ($)", min_value=0.0, step=10.0)
        if st.form_submit_button("Solicitar") and mascota and destino and oferta > 0:
            folio = op.solicitar_viaje(mascota, destino, oferta)
            st.session_state["aviso"] = f"Solicitud {folio} creada. Expira en {op.TTL_SOLICITUD} s."
            st.rerun()

    solicitudes = op.ver_solicitudes()
    with aceptar:
        st.markdown("**:material/local_taxi: Atender solicitud**")
        pendientes = [s for s in solicitudes if s["estado"] in ("solicitado", "contraoferta")]
        en_linea = [c for c in Chofer.find().all() if op.esta_en_linea(c)]
        if pendientes:
            s = st.selectbox("Solicitud", pendientes,
                             format_func=lambda s: f"#{s['folio']} {s['mascota']} ${s['tarifa']} ({s['estado']})")
            if s["estado"] == "contraoferta":
                st.write(f"{s['chofer']} pide ${s['contraoferta']}")
                if st.button("Aceptar contraoferta"):
                    avisar(op.aceptar_viaje, s["folio"], Chofer.get(s["chofer_pk"]), exito="Viaje aceptado.")
                if st.button("Rechazar"):
                    op.rechazar_contraoferta(s["folio"])
                    st.rerun()
            elif en_linea:
                c = st.selectbox("Chofer en línea", en_linea, format_func=lambda c: c.nombre)
                monto = st.number_input("Contraoferta ($)", min_value=0.0, step=10.0, value=float(s["tarifa"]))
                a1, a2, a3 = st.columns(3)
                if a1.button("Aceptar"):
                    avisar(op.aceptar_viaje, s["folio"], c, exito=f"Viaje #{s['folio']} aceptado por {c.nombre}.")
                if a2.button("Contraofertar"):
                    avisar(op.contraofertar, s["folio"], c, monto, exito="Contraoferta enviada al dueño.")
                if a3.button("Declinar"):
                    st.session_state["aviso"] = f"{c.nombre} declinó el viaje #{s['folio']}."
                    st.rerun()
            else:
                st.info("Conecta un chofer para atender la solicitud.")
        else:
            st.info("No hay solicitudes pendientes.")
    with completar:
        st.markdown("**:material/task_alt: Completar y cobrar**")
        en_curso = [s for s in solicitudes if s["estado"] == "en_curso"]
        if en_curso:
            s = st.selectbox("Viaje", en_curso, format_func=lambda s: f"#{s['folio']} {s['mascota']} con {s['chofer']}")
            if st.button("Completar"):
                avisar(op.completar_viaje, s["folio"], exito=f"Viaje #{s['folio']} completado y cobrado.")
        else:
            st.info("No hay viajes en curso.")

# billeteras (postgresql)
with billeteras_tab:
    tabla(pagos.billeteras(), ["Id", "Nombre", "Tipo", "Saldo"])
    recarga, cuenta = st.columns(2)
    usuarios = pagos.billeteras()
    with recarga.form("recargar", clear_on_submit=True):
        st.markdown("**:material/add_card: Recargar billetera**")
        u = st.selectbox("Usuario", [x for x in usuarios if x[2] == "dueno"], format_func=lambda x: x[1])
        monto = st.number_input("Monto ($)", min_value=0.0, step=50.0)
        if st.form_submit_button("Recargar") and u and monto > 0:
            nuevo = pagos.recargar(u[0], monto)
            st.session_state["aviso"] = f"Saldo de {u[1]}: ${nuevo}"
            st.rerun()
    with cuenta:
        st.markdown("**:material/list_alt: Estado de cuenta**")
        u = st.selectbox("Usuario", usuarios, format_func=lambda x: f"{x[1]} ({x[2]})", key="cuenta")
        tabla(pagos.estado_de_cuenta(u[0]), ["Cuándo", "Tipo", "Folio", "Monto"])

# reportes (postgresql)
with reportes_tab:
    viajes = pagos.viajes()
    a, b = st.columns(2)
    a.metric("Viajes cobrados", len(viajes))
    b.metric("Comisiones de la plataforma", f"${sum(v[6] for v in viajes):,.2f}")
    st.subheader("Historial de viajes")
    tabla(viajes, ["Folio", "Mascota", "Dueño", "Chofer", "Destino", "Tarifa", "Comisión", "Completado"])
    st.subheader("Resumen por chofer")
    tabla(pagos.resumen_choferes(), ["Chofer", "Zona", "Viajes", "Ganado"])
    if os.getenv("URL_AUDITOR"):
        st.subheader("Auditoría (usuario auditor)")
        with psycopg.connect(os.getenv("URL_AUDITOR")) as conn:
            tabla(conn.execute("SELECT cuando, usuario_bd, tabla, operacion, despues FROM auditoria "
                               "ORDER BY id DESC LIMIT 20").fetchall(),
                  ["Cuándo", "Usuario", "Tabla", "Operación", "Datos nuevos"])


# seguridad: cada usuario intenta algo y la base decide
def prueba_pg(usuario, url, sql):
    conn = psycopg.connect(url)
    try:
        conn.execute(sql)  # si no tiene permiso, postgres lanza el error aqui
        return usuario, sql, "permitido", ""
    except errors.InsufficientPrivilege as e:
        return usuario, sql, "denegado", str(e).splitlines()[0]
    finally:
        conn.rollback()  # nada de la prueba se guarda
        conn.close()


def prueba_redis(usuario, url, comando):
    try:
        redis.from_url(url, decode_responses=True).execute_command(*comando.split())
        return usuario, comando, "permitido", ""
    except redis.exceptions.NoPermissionError as e:
        return usuario, comando, "denegado", str(e)[:90]


with seguridad_tab:
    st.markdown("Cada usuario intenta operaciones permitidas y prohibidas. **Quien decide es la base de datos**, "
                "no la interfaz.")
    if st.button("Probar permisos", icon=":material/play_arrow:"):
        filas = [prueba_pg("app_web", os.getenv("DATABASE_URL"), "SELECT saldo FROM billeteras"),
                 prueba_pg("app_web", os.getenv("DATABASE_URL"), "UPDATE billeteras SET saldo = 999999"),
                 prueba_pg("app_web", os.getenv("DATABASE_URL"), "DELETE FROM viajes")]
        if os.getenv("URL_REPORTES"):
            filas += [prueba_pg("reportes", os.getenv("URL_REPORTES"), "SELECT * FROM resumen_choferes"),
                      prueba_pg("reportes", os.getenv("URL_REPORTES"), "SELECT email FROM usuarios")]
        if os.getenv("URL_AUDITOR"):
            filas += [prueba_pg("auditor", os.getenv("URL_AUDITOR"), "SELECT count(*) FROM auditoria"),
                      prueba_pg("auditor", os.getenv("URL_AUDITOR"), "SELECT saldo FROM billeteras")]
        usuario_redis = r.connection_pool.connection_kwargs.get("username") or "default"
        if usuario_redis != "default":
            filas += [prueba_redis(usuario_redis, os.getenv("REDIS_URL"), "GET petridepro:folio"),
                      prueba_redis(usuario_redis, os.getenv("REDIS_URL"), "GET petride:folio"),
                      prueba_redis(usuario_redis, os.getenv("REDIS_URL"), "KEYS *")]
        if os.getenv("REDIS_URL_REPORTES"):
            filas += [prueba_redis("reportes_petridepro", os.getenv("REDIS_URL_REPORTES"), "GET petridepro:folio"),
                      prueba_redis("reportes_petridepro", os.getenv("REDIS_URL_REPORTES"), "SET petridepro:folio 0")]
        tabla(filas, ["Usuario", "Operación", "Resultado", "Mensaje de la base"])

# conexion remota: de donde viene la conexion y si va cifrada
with conexion_tab:
    izq, der = st.columns(2)
    with izq:
        st.subheader("PostgreSQL (Neon, AWS us-east-1)")
        # neon termina el tls en su proxy, por eso el cifrado se revisa del lado del cliente
        with conectar_pg() as conn:
            usuario, version = conn.execute("SELECT current_user, current_setting('server_version')").fetchone()
            cifrado = "TLS (sslmode=require)" if conn.pgconn.ssl_in_use else "sin cifrar"
            tabla([(conn.info.host, usuario, cifrado, version)],
                  ["Host", "Usuario", "Cifrado", "Versión"])
    with der:
        st.subheader("Redis Cloud")
        datos = r.connection_pool.connection_kwargs
        inicio_ping = time.perf_counter()
        r.ping()
        ms = (time.perf_counter() - inicio_ping) * 1000
        cifrado = "TLS" if "SSL" in r.connection_pool.connection_class.__name__ else "sin cifrar (plan gratis)"
        tabla([(datos.get("host"), datos.get("port"), datos.get("username") or "default", cifrado, f"{ms:.0f} ms")],
              ["Host", "Puerto", "Usuario", "Cifrado", "Latencia"])
