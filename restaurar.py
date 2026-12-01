# restaura un respaldo hecho con respaldo.py y comprueba que quedo igual
# uso: python restaurar.py                       (el respaldo mas reciente)
#      python restaurar.py respaldos/<carpeta>
import base64
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import shutil

import psycopg
import redis
from dotenv import load_dotenv

load_dotenv()


def buscar(programa):
    for ruta in (os.getenv(programa.upper()), f"/Library/PostgreSQL/18/bin/{programa}", shutil.which(programa)):
        if ruta and Path(ruta).exists():
            return ruta
    raise SystemExit(f"no encuentro {programa}; instala postgresql 17 o superior")


carpeta = Path(sys.argv[1]) if len(sys.argv) > 1 else sorted(Path("respaldos").iterdir())[-1]
manifiesto = json.loads((carpeta / "manifiesto.json").read_text())

# 1. integridad: si el sha256 no coincide, el archivo se corrompio y no se restaura
for base in ("postgres", "redis"):
    archivo = carpeta / manifiesto[base]["archivo"]
    if hashlib.sha256(archivo.read_bytes()).hexdigest() != manifiesto[base]["sha256"]:
        raise SystemExit(f"{archivo} no coincide con su sha256, no se restaura")
print(f"restaurando {carpeta} (integridad ok)")

# 2. postgresql: borra y vuelve a crear los objetos del esquema petride con sus datos y permisos
subprocess.run([buscar("pg_restore"), "--clean", "--if-exists", "--single-transaction",
                "--dbname", os.getenv("URL_ADMIN"), str(carpeta / manifiesto["postgres"]["archivo"])], check=True)

# 3. redis: RESTORE con REPLACE y el ttl que le quedaba a cada clave
r = redis.from_url(os.getenv("REDIS_URL_ADMIN") or os.getenv("REDIS_URL"))  # RESTORE es comando peligroso: solo el admin
with r.pipeline(transaction=False) as p:
    for linea in (carpeta / manifiesto["redis"]["archivo"]).read_text().splitlines():
        c = json.loads(linea)
        p.restore(c["clave"], c["ttl_ms"], base64.b64decode(c["datos"]), replace=True)
    p.execute()

# 4. verificacion: los conteos deben ser los mismos que en el respaldo
with psycopg.connect(os.getenv("URL_ADMIN")) as conn:
    for tabla, esperado in manifiesto["postgres"]["filas"].items():
        real = conn.execute(f"SELECT count(*) FROM petride.{tabla}").fetchone()[0]
        print(f"  postgres {tabla:<12} {real:>5} (respaldo: {esperado}) {'ok' if real == esperado else 'DIFERENTE'}")
claves = sum(1 for _ in r.scan_iter("petridepro:*", count=500))
print(f"  redis claves petridepro:*  {claves} (respaldo: {manifiesto['redis']['claves']})")
