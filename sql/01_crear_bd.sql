-- base relacional de petride pro: cuentas, billeteras, cobros e historial
-- uso: psql "$DATABASE_URL" -f sql/01_crear_bd.sql
-- redis guarda lo que dura poco; aqui va lo que no se puede perder

DROP SCHEMA IF EXISTS petride CASCADE;
CREATE SCHEMA petride;
SET search_path = petride;

CREATE TABLE usuarios (
    id         int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre     varchar(80)  NOT NULL,
    email      varchar(120) NOT NULL UNIQUE,
    tipo       varchar(10)  NOT NULL CHECK (tipo IN ('dueno', 'chofer', 'plataforma')),
    creado_en  timestamptz  NOT NULL DEFAULT now()
);

-- el check impide saldos negativos aunque dos cobros lleguen al mismo tiempo
CREATE TABLE billeteras (
    usuario_id int PRIMARY KEY REFERENCES usuarios (id),
    saldo      numeric(10, 2) NOT NULL DEFAULT 0 CHECK (saldo >= 0)
);

CREATE TABLE choferes (
    usuario_id int PRIMARY KEY REFERENCES usuarios (id),
    redis_pk   varchar(40) NOT NULL UNIQUE,
    vehiculo   varchar(60) NOT NULL,
    zona       varchar(40) NOT NULL,
    jaulas     smallint    NOT NULL CHECK (jaulas BETWEEN 1 AND 6)
);

-- el folio es la llave: un viaje no se puede cobrar dos veces
CREATE TABLE viajes (
    folio         int PRIMARY KEY,
    dueno_id      int NOT NULL REFERENCES usuarios (id),
    chofer_id     int NOT NULL REFERENCES choferes (usuario_id),
    mascota       varchar(60)  NOT NULL,
    destino       varchar(120) NOT NULL,
    tarifa        numeric(10, 2) NOT NULL CHECK (tarifa > 0),
    comision      numeric(10, 2) NOT NULL CHECK (comision >= 0 AND comision < tarifa),
    completado_en timestamptz NOT NULL DEFAULT now()
);

-- cada peso que se mueve queda registrado; la suma de un cobro da cero
CREATE TABLE movimientos (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    usuario_id int NOT NULL REFERENCES usuarios (id),
    folio      int REFERENCES viajes (folio),
    tipo       varchar(10) NOT NULL CHECK (tipo IN ('recarga', 'cobro', 'pago', 'comision')),
    monto      numeric(10, 2) NOT NULL CHECK (monto <> 0),
    creado_en  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE auditoria (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tabla      varchar(30) NOT NULL,
    operacion  varchar(10) NOT NULL,
    usuario_bd varchar(60) NOT NULL DEFAULT current_user,
    ip         inet DEFAULT inet_client_addr(),
    antes      jsonb,
    despues    jsonb,
    cuando     timestamptz NOT NULL DEFAULT now()
);

-- indices para las consultas que mas se usan
CREATE INDEX viajes_dueno_idx      ON viajes (dueno_id, completado_en DESC);
CREATE INDEX viajes_chofer_idx     ON viajes (chofer_id, completado_en DESC);
CREATE INDEX movimientos_usr_idx   ON movimientos (usuario_id, creado_en DESC);
CREATE INDEX movimientos_folio_idx ON movimientos (folio);
CREATE INDEX auditoria_cuando_idx  ON auditoria (cuando DESC);

-- vista para reportes, sin correos
CREATE VIEW resumen_choferes AS
SELECT c.usuario_id, u.nombre, c.zona,
       count(v.folio)                         AS viajes,
       coalesce(sum(v.tarifa - v.comision), 0) AS ganado
FROM choferes c
JOIN usuarios u ON u.id = c.usuario_id
LEFT JOIN viajes v ON v.chofer_id = c.usuario_id
GROUP BY c.usuario_id, u.nombre, c.zona;

-- diccionario de datos: se lee con \d+ o desde information_schema
COMMENT ON TABLE usuarios IS 'Dueños de mascotas, choferes y la cuenta de la plataforma';
COMMENT ON COLUMN usuarios.tipo IS 'dueno, chofer o plataforma';
COMMENT ON TABLE billeteras IS 'Saldo de cada usuario; nunca puede ser negativo';
COMMENT ON TABLE choferes IS 'Datos fijos del chofer; redis_pk liga con petridepro:chofer:<pk>';
COMMENT ON COLUMN choferes.jaulas IS 'Jaulas del vehículo; las libres viven en Redis';
COMMENT ON TABLE viajes IS 'Historial de viajes cobrados; el folio viene de Redis (INCR)';
COMMENT ON COLUMN viajes.comision IS 'Parte de la tarifa que se queda la plataforma (15%)';
COMMENT ON TABLE movimientos IS 'Libro de movimientos: recargas, cobros, pagos y comisiones';
COMMENT ON COLUMN movimientos.monto IS 'Negativo si sale de la billetera, positivo si entra';
COMMENT ON TABLE auditoria IS 'Quién cambió qué, desde qué IP y cuándo (lo llena un trigger)';
COMMENT ON COLUMN usuarios.id IS 'Identificador del usuario (lo genera la base)';
COMMENT ON COLUMN usuarios.nombre IS 'Nombre visible del usuario';
COMMENT ON COLUMN usuarios.email IS 'Correo único; no lo ve el rol de reportes';
COMMENT ON COLUMN usuarios.creado_en IS 'Fecha de alta';
COMMENT ON COLUMN billeteras.usuario_id IS 'Dueño de la billetera (una por usuario)';
COMMENT ON COLUMN billeteras.saldo IS 'Saldo en pesos; CHECK saldo >= 0';
COMMENT ON COLUMN choferes.usuario_id IS 'Cuenta del chofer en usuarios';
COMMENT ON COLUMN choferes.redis_pk IS 'pk del hash petridepro:chofer:<pk> en Redis';
COMMENT ON COLUMN choferes.vehiculo IS 'Modelo del vehículo';
COMMENT ON COLUMN choferes.zona IS 'Zona de la ciudad donde trabaja';
COMMENT ON COLUMN viajes.folio IS 'Folio del viaje (INCR en Redis); llave primaria: no se cobra dos veces';
COMMENT ON COLUMN viajes.dueno_id IS 'Usuario que pagó el viaje';
COMMENT ON COLUMN viajes.chofer_id IS 'Chofer que hizo el viaje';
COMMENT ON COLUMN viajes.mascota IS 'Nombre de la mascota al momento del viaje';
COMMENT ON COLUMN viajes.destino IS 'Destino del viaje';
COMMENT ON COLUMN viajes.tarifa IS 'Precio final acordado (oferta o contraoferta)';
COMMENT ON COLUMN viajes.completado_en IS 'Fecha en que se completó y cobró';
COMMENT ON COLUMN movimientos.id IS 'Identificador del movimiento';
COMMENT ON COLUMN movimientos.usuario_id IS 'Billetera afectada';
COMMENT ON COLUMN movimientos.folio IS 'Viaje relacionado (vacío en recargas)';
COMMENT ON COLUMN movimientos.tipo IS 'recarga, cobro, pago o comision';
COMMENT ON COLUMN movimientos.creado_en IS 'Fecha del movimiento';
COMMENT ON COLUMN auditoria.id IS 'Identificador del registro de auditoría';
COMMENT ON COLUMN auditoria.tabla IS 'Tabla que cambió';
COMMENT ON COLUMN auditoria.operacion IS 'INSERT, UPDATE o DELETE';
COMMENT ON COLUMN auditoria.usuario_bd IS 'Usuario de base de datos que hizo el cambio';
COMMENT ON COLUMN auditoria.ip IS 'IP desde donde se conectó';
COMMENT ON COLUMN auditoria.antes IS 'Fila antes del cambio (JSON)';
COMMENT ON COLUMN auditoria.despues IS 'Fila después del cambio (JSON)';
COMMENT ON COLUMN auditoria.cuando IS 'Fecha y hora del cambio';
COMMENT ON VIEW resumen_choferes IS 'Viajes y ganancias por chofer, sin datos personales';
