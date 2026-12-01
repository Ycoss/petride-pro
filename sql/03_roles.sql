-- usuarios, roles y privilegios (minimo privilegio)
-- las contraseñas no van en el repo, se pasan al correr el script:
-- psql "$DATABASE_URL" -v clave_app='...' -v clave_reportes='...' -v clave_auditor='...' -f sql/03_roles.sql
--
-- rol (grupo, sin login)  que puede hacer
-- pr_app                  leer catalogos, registrar usuarios y choferes, cobrar y recargar (solo con funciones)
-- pr_reportes             leer la vista resumen_choferes y los viajes
-- pr_auditor              leer la auditoria
--
-- usuario (con login)     rol
-- app_web                 pr_app       la app de streamlit
-- reportes                pr_reportes
-- auditor                 pr_auditor

SET search_path = petride;

DROP ROLE IF EXISTS app_web, reportes, auditor;
DROP ROLE IF EXISTS pr_app, pr_reportes, pr_auditor;

CREATE ROLE pr_app NOLOGIN;
CREATE ROLE pr_reportes NOLOGIN;
CREATE ROLE pr_auditor NOLOGIN;

-- nadie entra al esquema si no se le da permiso
REVOKE ALL ON SCHEMA petride FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA petride FROM PUBLIC;
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA petride FROM PUBLIC;
GRANT USAGE ON SCHEMA petride TO pr_app, pr_reportes, pr_auditor;

-- app: puede leer y dar de alta, pero el dinero solo se mueve con las funciones
GRANT SELECT ON usuarios, choferes, billeteras, viajes, movimientos, resumen_choferes TO pr_app;
GRANT INSERT ON usuarios, choferes TO pr_app;
GRANT UPDATE (nombre, email) ON usuarios TO pr_app;
GRANT UPDATE (vehiculo, zona, jaulas) ON choferes TO pr_app;
GRANT EXECUTE ON FUNCTION recargar(int, numeric), cobrar_viaje(int, int, int, text, text, numeric),
    estado_de_cuenta(int, int) TO pr_app;

-- reportes: sin correos ni saldos
GRANT SELECT ON resumen_choferes, viajes TO pr_reportes;

-- auditor: solo la bitacora
GRANT SELECT ON auditoria TO pr_auditor;

CREATE ROLE app_web LOGIN PASSWORD :'clave_app' IN ROLE pr_app;
CREATE ROLE reportes LOGIN PASSWORD :'clave_reportes' IN ROLE pr_reportes;
CREATE ROLE auditor LOGIN PASSWORD :'clave_auditor' IN ROLE pr_auditor;

-- que las sesiones caigan en el esquema correcto
ALTER ROLE app_web SET search_path = petride;
ALTER ROLE reportes SET search_path = petride;
ALTER ROLE auditor SET search_path = petride;
