-- Migración 0001 — esquema inicial de Presupuesto-DMC (ADR-0003).
-- Es el db/schema.sql con el que arrancó el proyecto. NO se edita: los cambios van en migraciones nuevas.
--
-- Conserva IF NOT EXISTS para que una base creada antes del ADR-0003 (con las tablas, pero con
-- user_version = 0) pase a la versión 1 sin errores ni cambios.
-- No lleva BEGIN/COMMIT ni PRAGMA: la transacción y user_version los maneja app/migraciones.py.
--
-- Convenciones:
--   - Montos en INTEGER de céntimos (sin errores de redondeo).
--   - Fechas en TEXT ISO: 'YYYY-MM-DD'; meses 'YYYY-MM'; instantes 'YYYY-MM-DDTHH:MM:SSZ' (UTC).

-- ---------------------------------------------------------------------------
-- Contexto usuarios (dueño: app/usuarios.py)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS usuario (
    id               INTEGER PRIMARY KEY,
    nombre_usuario   TEXT    NOT NULL COLLATE NOCASE UNIQUE
                             CHECK (length(trim(nombre_usuario)) > 0),
    hash_contrasena  TEXT    NOT NULL,  -- Argon2id; nunca la contraseña en claro
    creado_en        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
) STRICT;

CREATE TABLE IF NOT EXISTS sesion (
    id          INTEGER PRIMARY KEY,
    usuario_id  INTEGER NOT NULL REFERENCES usuario (id) ON DELETE CASCADE,
    token_hash  TEXT    NOT NULL UNIQUE,  -- SHA-256 del token; nunca el token en claro
    creada_en   TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    expira_en   TEXT    NOT NULL,
    CHECK (expira_en > creada_en)
) STRICT;

CREATE INDEX IF NOT EXISTS ix_sesion_usuario ON sesion (usuario_id);

-- ---------------------------------------------------------------------------
-- Contexto categorías (dueño: app/categorias.py)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS categoria (
    id          INTEGER PRIMARY KEY,
    usuario_id  INTEGER NOT NULL REFERENCES usuario (id),
    nombre      TEXT    NOT NULL CHECK (length(trim(nombre)) > 0),
    tipo        TEXT    NOT NULL CHECK (tipo IN ('ingreso', 'gasto')),
    estado      TEXT    NOT NULL DEFAULT 'activa'
                        CHECK (estado IN ('activa', 'inactiva')),
    UNIQUE (usuario_id, nombre, tipo),
    -- Destino de las FK compuestas: garantiza mismo usuario y mismo tipo.
    UNIQUE (id, usuario_id, tipo)
) STRICT;

-- ---------------------------------------------------------------------------
-- Contexto presupuestos (dueño: app/presupuestos.py)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS presupuesto (
    id              INTEGER PRIMARY KEY,
    usuario_id      INTEGER NOT NULL,
    categoria_id    INTEGER NOT NULL,
    -- Columna fija: con la FK compuesta solo admite categorías de gasto.
    tipo_categoria  TEXT    NOT NULL DEFAULT 'gasto' CHECK (tipo_categoria = 'gasto'),
    -- IS (no =): date() devuelve NULL ante un mes inválido y un CHECK NULL se aprueba.
    mes             TEXT    NOT NULL CHECK (date(mes || '-01') IS mes || '-01'),
    limite          INTEGER NOT NULL CHECK (limite > 0),  -- céntimos
    estado          TEXT    NOT NULL DEFAULT 'abierto'
                            CHECK (estado IN ('abierto', 'cerrado')),
    FOREIGN KEY (categoria_id, usuario_id, tipo_categoria)
        REFERENCES categoria (id, usuario_id, tipo),
    UNIQUE (usuario_id, categoria_id, mes)
) STRICT;

-- ---------------------------------------------------------------------------
-- Contexto movimientos (dueño: app/movimientos.py)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS movimiento (
    id            INTEGER PRIMARY KEY,
    usuario_id    INTEGER NOT NULL,
    categoria_id  INTEGER NOT NULL,
    tipo          TEXT    NOT NULL CHECK (tipo IN ('ingreso', 'gasto')),
    monto         INTEGER NOT NULL CHECK (monto > 0),  -- céntimos
    fecha         TEXT    NOT NULL CHECK (fecha IS date(fecha)),  -- IS: ver nota en presupuesto.mes
    descripcion   TEXT,
    estado        TEXT    NOT NULL DEFAULT 'registrado'
                          CHECK (estado IN ('registrado', 'anulado')),
    creado_en     TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    -- El movimiento va a una categoría de su mismo tipo y de su mismo usuario.
    FOREIGN KEY (categoria_id, usuario_id, tipo)
        REFERENCES categoria (id, usuario_id, tipo)
) STRICT;

-- Saldo del mes: filtra por usuario y rango de fechas.
CREATE INDEX IF NOT EXISTS ix_movimiento_usuario_fecha ON movimiento (usuario_id, fecha);
-- Gasto por categoría, validación del presupuesto y FK hacia categoria.
CREATE INDEX IF NOT EXISTS ix_movimiento_categoria_fecha ON movimiento (categoria_id, fecha);
