-- prueba de eficiencia: la misma consulta con y sin indice sobre 60,000 viajes
-- uso: psql "$URL_ADMIN" -f sql/04_eficiencia.sql
-- todo corre dentro de una transaccion que termina en ROLLBACK: no deja datos ni borra el indice
--
-- resultado medido en neon (2026-12-01):
--   con viajes_dueno_idx:  Index Scan,              0.037 ms
--   sin indice:            Seq Scan + Sort (60,001 filas leidas), 5.917 ms

BEGIN;
SET search_path = petride;
ALTER TABLE viajes DISABLE TRIGGER auditar_viajes;

INSERT INTO viajes (folio, dueno_id, chofer_id, mascota, destino, tarifa, comision, completado_en)
SELECT 100000 + g, (ARRAY[2, 3, 4])[1 + g % 3], 5, 'Mascota ' || g, 'Destino', 100, 15,
       now() - g * interval '1 minute'
FROM generate_series(1, 60000) g;
ANALYZE viajes;

\echo '=== con indice (historial de un dueño, los 20 mas recientes)'
EXPLAIN (ANALYZE, COSTS OFF)
SELECT folio, mascota, tarifa FROM viajes WHERE dueno_id = 4 ORDER BY completado_en DESC LIMIT 20;

DROP INDEX viajes_dueno_idx;

\echo '=== sin indice'
EXPLAIN (ANALYZE, COSTS OFF)
SELECT folio, mascota, tarifa FROM viajes WHERE dueno_id = 4 ORDER BY completado_en DESC LIMIT 20;

ROLLBACK;
