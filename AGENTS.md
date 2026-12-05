# AGENTS.md — Presupuesto-DMC

## 1. Qué es el sistema
Sistema de presupuesto personal: registra ingresos, gastos por categoría y calcula el saldo del mes.
API en FastAPI, pantalla en Streamlit y base SQLite; dependencias gestionadas con Poetry (package-mode = false).

## 2. Comandos (siempre vía Poetry)
- Instalar dependencias: `poetry install`
- Ejecutar pruebas: `poetry run pytest -q`
- Revisar estilo: `poetry run ruff check .`
- Activar los hooks de git (una vez por clon): `poetry run pre-commit install`
- Ejecutar los hooks sobre todo el repo: `poetry run pre-commit run --all-files`

## 3. Arquitectura
- `app/`      — código de la aplicación (API FastAPI, lógica de dominio, pantalla Streamlit).
- `tests/`    — pruebas con pytest; una o más por cada endpoint.
- `scripts/`  — scripts de utilidad (inicialización, migraciones, carga de datos).
- `db/`       — esquema y migraciones SQL de SQLite.
- `docs/adr/` — registros de decisiones de arquitectura (ADR), uno por decisión.

## 4. Reglas
- Agrega dependencias solo con `poetry add <paquete>` (o `poetry add --group dev <paquete>`).
  Nunca edites a mano `pyproject.toml` ni `poetry.lock` para añadirlas, y no uses `pip install`.
- Todo SQL va parametrizado (`?` o parámetros con nombre). Nunca armes consultas con f-strings,
  `%` ni concatenación de strings.
- Cada endpoint nuevo o modificado debe tener su prueba en `tests/`, y debe pasar
  `poetry run pytest -q` antes de dar el cambio por terminado.
- Antes de cada commit, pre-commit ejecuta ruff (`.pre-commit-config.yaml`). Si falla, corrige el código
  y vuelve a intentar; nunca uses `git commit --no-verify` ni desactives el hook. Ejecuta
  `poetry run ruff check .` antes de dar un cambio por terminado.
- No leas, no abras ni muestres `.env` ni el contenido de `data/`. Contienen secretos y datos personales.
- No inventes comandos: usa solo los de la sección 2 hasta que se documenten otros aquí.

## 5. Glosario
- **Movimiento:** ingreso o gasto con fecha, monto y categoría. Tipo: `ingreso` | `gasto`. Estados: `registrado` → `anulado`.
- **Categoría:** grupo que clasifica los movimientos. Estados: `activa` | `inactiva` (una inactiva no acepta movimientos nuevos).
- **Presupuesto mensual:** límite de gasto por categoría y mes. Estados: `abierto` → `cerrado` (cerrado no se edita).
- **Consumo del presupuesto:** gasto acumulado frente al límite. Estados: `dentro_del_limite` | `excedido`.
- **Saldo del mes:** ingresos − gastos registrados del mes. Sin estados; se calcula, no se guarda.