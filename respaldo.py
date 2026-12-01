# programa de respaldo de las dos bases (se corre desde otra maquina: la copia queda fuera de la nube)
# uso: python respaldo.py
#
# postgresql (neon):  pg_dump en formato custom del esquema petride
# redis (redis cloud): SCAN + DUMP + PTTL de cada clave petridepro:* (el plan gratis no trae respaldos)
# cada respaldo lleva un manifiesto con conteos y sha256 para comprobar que no se corrompio
# si existe RESPALDO_REMOTO (por ejemplo una carpeta de google drive o icloud) se copia ahi tambien
import base64
import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import psycopg
import redis
from dotenv import load_dotenv

load_dotenv()
CARPETA = Path("respaldos")
GUARDAR = 7  # respaldos que se conservan


def buscar(programa):
    for ruta in (os.getenv(programa.upper()), f"/Library/PostgreSQL/18/bin/{programa}", shutil.which(programa)):
        if ruta and Path(ruta).exists():
            return ruta
    raise SystemExit(f"no encuentro {programa}; instala postgresql 17 o superior")


def sha256(archivo):
    return hashlib.sha256(archivo.read_bytes()).hexdigest()


def respaldar_postgres(destino):
    archivo = destino / "postgres.dump"
    subprocess.run([buscar("pg_dump"), "--format=custom", "--schema=petride", "--file", str(archivo),
                    os.getenv("URL_ADMIN")], check=True)
    with psycopg.connect(os.getenv("URL_ADMIN")) as conn:
        conteos = {t: conn.execute(f"SELECT count(*) FROM petride.{t}").fetchone()[0]
                   for t in ("usuarios", "billeteras", "choferes", "viajes", "movimientos", "auditoria")}
    return archivo, conteos


def respaldar_redis(destino):
    r = redis.from_url(os.getenv("REDIS_URL_ADMIN") or os.getenv("REDIS_URL"))  # sin decode: DUMP regresa bytes
    archivo = destino / "redis.jsonl"
    claves = 0
    with archivo.open("w") as f:
        for clave in r.scan_iter("petridepro:*", count=500):
            datos, ttl = r.dump(clave), r.pttl(clave)
            if datos is None:  # expiro mientras se respaldaba
                continue
            f.write(json.dumps({"clave": clave.decode(), "ttl_ms": max(ttl, 0),
                                "datos": base64.b64encode(datos).decode()}) + "\n")
            claves += 1
    return archivo, {"claves": claves}


destino = CARPETA / datetime.now().strftime("%Y-%m-%d_%H%M%S")
destino.mkdir(parents=True)
inicio = datetime.now()
pg, conteos_pg = respaldar_postgres(destino)
rd, conteos_rd = respaldar_redis(destino)
manifiesto = {"fecha": inicio.isoformat(timespec="seconds"),
              "segundos": round((datetime.now() - inicio).total_seconds(), 1),
              "postgres": {"archivo": pg.name, "sha256": sha256(pg), "filas": conteos_pg},
              "redis": {"archivo": rd.name, "sha256": sha256(rd), **conteos_rd}}
(destino / "manifiesto.json").write_text(json.dumps(manifiesto, indent=2, ensure_ascii=False))

if os.getenv("RESPALDO_REMOTO"):
    shutil.copytree(destino, Path(os.getenv("RESPALDO_REMOTO")) / destino.name)

for viejo in sorted(CARPETA.iterdir())[:-GUARDAR]:  # retencion
    shutil.rmtree(viejo)

print(f"respaldo listo en {destino} ({manifiesto['segundos']} s)")
print(json.dumps(manifiesto, indent=2, ensure_ascii=False))
