-- Esquema de Presupuesto-DMC (SQLite >= 3.37 por las tablas STRICT).
-- Diseño y justificación: docs/arquitectura.md, sección 4.
--
-- FOTO DE REFERENCIA (ADR-0003): este archivo NO se aplica a ninguna base. El esquema real se construye
-- con las migraciones de db/migraciones/ (app/migraciones.py). Al agregar una migración, actualiza este
-- archivo en el mismo cambio: tests/test_migraciones.py verifica que ambos den el mismo esquema.
--
-- db.py debe ejecutar en CADA conexión, antes de usar la base:
--   PRAGMA foreign_keys = ON;   -- SQLite las trae apagadas por defecto
--   PRAGMA journal_mode = WAL;  -- lecturas concurrentes mientras otro usuario escribe
--
-- Convenciones:
--   - Montos en INTEGER de céntimos (sin errores de redondeo).
--   - Fechas en TEXT ISO: 'YYYY-MM-DD'; meses 'YYYY-MM'; instantes 'YYYY-MM-DDTHH:MM:SSZ' (UTC).
--   - IF NOT EXISTS: el script se puede aplicar varias veces sin error.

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
