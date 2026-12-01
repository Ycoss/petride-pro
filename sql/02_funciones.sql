-- reglas de negocio en pl/pgsql: la app no toca saldos directo, llama a estas funciones
-- uso: psql "$DATABASE_URL" -f sql/02_funciones.sql
SET search_path = petride;

-- auditoria: un solo trigger para todas las tablas importantes
CREATE OR REPLACE FUNCTION auditar() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = petride, pg_temp AS $$
BEGIN
    INSERT INTO auditoria (tabla, operacion, usuario_bd, antes, despues)
    VALUES (TG_TABLE_NAME, TG_OP, session_user,
            CASE WHEN TG_OP <> 'INSERT' THEN to_jsonb(OLD) END,
            CASE WHEN TG_OP <> 'DELETE' THEN to_jsonb(NEW) END);
    RETURN NULL;
END $$;

CREATE TRIGGER auditar_usuarios AFTER INSERT OR UPDATE OR DELETE ON usuarios
    FOR EACH ROW EXECUTE FUNCTION auditar();
CREATE TRIGGER auditar_billeteras AFTER INSERT OR UPDATE OR DELETE ON billeteras
    FOR EACH ROW EXECUTE FUNCTION auditar();
CREATE TRIGGER auditar_viajes AFTER INSERT OR UPDATE OR DELETE ON viajes
    FOR EACH ROW EXECUTE FUNCTION auditar();

-- toda cuenta nueva nace con su billetera en cero
CREATE OR REPLACE FUNCTION crear_billetera() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = petride, pg_temp AS $$
BEGIN
    INSERT INTO billeteras (usuario_id) VALUES (NEW.id);
    RETURN NEW;
END $$;

CREATE TRIGGER nueva_billetera AFTER INSERT ON usuarios
    FOR EACH ROW EXECUTE FUNCTION crear_billetera();

CREATE OR REPLACE FUNCTION recargar(p_usuario int, p_monto numeric) RETURNS numeric
LANGUAGE plpgsql SECURITY DEFINER SET search_path = petride, pg_temp AS $$
DECLARE
    v_saldo numeric;
BEGIN
    IF p_monto <= 0 THEN
        RAISE EXCEPTION 'el monto debe ser mayor a cero';
    END IF;
    UPDATE billeteras SET saldo = saldo + p_monto WHERE usuario_id = p_usuario
    RETURNING saldo INTO v_saldo;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'no existe el usuario %', p_usuario;
    END IF;
    INSERT INTO movimientos (usuario_id, tipo, monto) VALUES (p_usuario, 'recarga', p_monto);
    RETURN v_saldo;
END $$;

-- cobra un viaje completado: todo o nada
-- 1. bloquea las tres billeteras siempre en el mismo orden (asi no hay deadlock)
-- 2. si el folio ya se cobro, no hace nada (otro hilo gano)
-- 3. dueno paga la tarifa, chofer recibe 85 %, plataforma 15 %
CREATE OR REPLACE FUNCTION cobrar_viaje(p_folio int, p_dueno int, p_chofer int, p_mascota text,
                                        p_destino text, p_tarifa numeric) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = petride, pg_temp AS $$
DECLARE
    v_plataforma int;
    v_comision   numeric := round(p_tarifa * 0.15, 2);
    v_saldo      numeric;
BEGIN
    SELECT id INTO STRICT v_plataforma FROM usuarios WHERE tipo = 'plataforma';

    PERFORM 1 FROM billeteras
    WHERE usuario_id IN (p_dueno, p_chofer, v_plataforma)
    ORDER BY usuario_id
    FOR UPDATE;

    IF EXISTS (SELECT 1 FROM viajes WHERE folio = p_folio) THEN
        RETURN 'ya_cobrado';
    END IF;

    SELECT saldo INTO v_saldo FROM billeteras WHERE usuario_id = p_dueno;
    IF v_saldo IS NULL OR v_saldo < p_tarifa THEN
        RAISE EXCEPTION 'saldo insuficiente: tiene %, el viaje cuesta %', coalesce(v_saldo, 0), p_tarifa
            USING ERRCODE = 'check_violation';
    END IF;

    INSERT INTO viajes (folio, dueno_id, chofer_id, mascota, destino, tarifa, comision)
    VALUES (p_folio, p_dueno, p_chofer, p_mascota, p_destino, p_tarifa, v_comision);

    UPDATE billeteras SET saldo = saldo - p_tarifa WHERE usuario_id = p_dueno;
    UPDATE billeteras SET saldo = saldo + p_tarifa - v_comision WHERE usuario_id = p_chofer;
    UPDATE billeteras SET saldo = saldo + v_comision WHERE usuario_id = v_plataforma;

    INSERT INTO movimientos (usuario_id, folio, tipo, monto) VALUES
        (p_dueno, p_folio, 'cobro', -p_tarifa),
        (p_chofer, p_folio, 'pago', p_tarifa - v_comision),
        (v_plataforma, p_folio, 'comision', v_comision);
    RETURN 'cobrado';
END $$;

-- consulta para la app: ultimos movimientos de un usuario
CREATE OR REPLACE FUNCTION estado_de_cuenta(p_usuario int, p_limite int DEFAULT 20)
RETURNS TABLE (cuando timestamptz, tipo varchar, folio int, monto numeric)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = petride, pg_temp AS $$
    SELECT creado_en, tipo, folio, monto FROM movimientos
    WHERE usuario_id = p_usuario
    ORDER BY creado_en DESC
    LIMIT p_limite;
$$;
