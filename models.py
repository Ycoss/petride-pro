# modelos de redis-om, cada objeto se guarda como hash
# index=True va en la clase (en redis-om 1.2 dentro de Meta no se lee)
from redis_om import HashModel, Field
from config import redis_conn


class Mascota(HashModel, index=True):
    nombre: str
    especie: str = Field(index=True)
    tamano: str
    peso_kg: float = Field(index=True)
    dueno: str = Field(index=True)
    dueno_id: int = Field(index=True)  # id del usuario en postgresql

    class Meta:
        database = redis_conn
        global_key_prefix = "petridepro"
        model_key_prefix = "mascota"


class Chofer(HashModel, index=True):
    nombre: str
    vehiculo: str
    zona: str = Field(index=True)
    jaulas: int
    usuario_id: int = Field(index=True)  # id del usuario en postgresql

    class Meta:
        database = redis_conn
        global_key_prefix = "petridepro"
        model_key_prefix = "chofer"
