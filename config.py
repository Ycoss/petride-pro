# conexiones a redis y postgresql, las urls se leen del .env
import os
import psycopg
from dotenv import load_dotenv
from redis_om import get_redis_connection

load_dotenv()

redis_conn = get_redis_connection(
    url=os.getenv("REDIS_URL"),
    decode_responses=True
)


# una conexion por operacion; con "with" hace commit al salir o rollback si hubo error
def conectar_pg():
    return psycopg.connect(os.getenv("DATABASE_URL"))
