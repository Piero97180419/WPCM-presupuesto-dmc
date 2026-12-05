# Arquitectura de Presupuesto-DMC

Stack y justificación: ver [ADR 0001](adr/0001-stack.md).

## 1. Contexto (C4 nivel 1)

```mermaid
flowchart LR
    cliente["👤 Cliente de presupuesto<br/>registra ingresos y gastos"]
    dev["👤 Desarrollador"]
    agente["🤖 Agente IA<br/>lee, prueba y modifica"]
    sistema["Presupuesto-DMC<br/>[Sistema]<br/>saldo del mes por categoría"]

    cliente -->|"usa"| sistema
    dev -->|"desarrolla y opera"| sistema
    dev -->|"delega tareas"| agente
    agente -->|"consulta y cambia"| sistema
```

## 2. Contenedores (C4 nivel 2)

```mermaid
flowchart LR
    cliente["👤 Cliente de presupuesto"]
    agente["🤖 Agente IA"]

    subgraph sistema["Presupuesto-DMC"]
        ui["Pantalla<br/>[Streamlit]"]
        subgraph api["API [FastAPI]"]
            catalogo["Contexto<br/>Catálogo"]
            pedidos["Contexto<br/>Pedidos"]
        end
        mcp["Servidores MCP"]
        db[("SQLite<br/>[archivo local]")]
    end

    cliente -->|"usa"| ui
    ui -->|"HTTP/JSON"| api
    catalogo -->|"SQL param."| db
    pedidos -->|"SQL param."| db
    agente -->|"MCP"| mcp
    mcp -->|"solo lectura"| db
    mcp -->|"escrituras vía HTTP"| api
```

**Regla clave:** el agente nunca escribe directo en SQLite. Toda escritura pasa por la API, que valida con Pydantic y está cubierta por pruebas.

## 3. Componentes de la API (C4 nivel 3)

Estructura del monolito modular: ver [ADR 0002](adr/0002-structure.md). Un router por contexto más los módulos compartidos.

| Componente | Tipo | Responsabilidad |
|---|---|---|
| `app/main.py` | Arranque | Crea la app FastAPI, incluye los routers y expone `/salud`. |
| `app/categorias.py` | Router | Contexto **categorías**: listar y crear. |
| `app/presupuestos.py` | Router | Contexto **presupuestos**: límite mensual por categoría. |
| `app/movimientos.py` | Router | Contexto **movimientos**: registrar ingresos y gastos; responde 409 si un gasto supera el presupuesto del mes. |
| `app/resumen.py` | Router (solo lectura) | Saldo del mes y gasto por categoría, calculados con `SUM`. |
| `app/modelos.py` | Modelos Pydantic | Contratos: `Categoria`, `Presupuesto`, `MovimientoNuevo` (monto > 0, tipo ingreso/gasto), `Resumen`. |
| `app/db.py` | Acceso a datos | Conexión SQLite con `PRAGMA foreign_keys = ON`; ruta configurable con `PRESUPUESTO_DB` para las pruebas. |

```mermaid
flowchart LR
    ui["Pantalla<br/>[Streamlit]"]
    sqlite[("SQLite<br/>presupuesto.db")]

    subgraph api["API [FastAPI]"]
        main["main.py<br/>[arranque]"]

        subgraph routers["Routers"]
            cat["categorias.py"]
            pre["presupuestos.py"]
            mov["movimientos.py"]
            res["resumen.py<br/>[solo lectura]"]
        end

        modelos["modelos.py<br/>[Pydantic]"]
        db["db.py<br/>[acceso a datos]"]
    end

    ui -->|"HTTP/JSON"| main
    main -->|"include_router"| cat
    main -->|"include_router"| pre
    main -->|"include_router"| mov
    main -->|"include_router"| res

    cat -->|"valida con"| modelos
    pre -->|"valida con"| modelos
    mov -->|"valida con"| modelos
    res -->|"responde con"| modelos

    mov -.->|"consulta límite"| pre

    cat -->|"get_conn"| db
    pre -->|"get_conn"| db
    mov -->|"get_conn"| db
    res -->|"get_conn"| db

    db -->|"SQL param."| sqlite
```

**Cómo se conectan**
1. Streamlit llama por HTTP a la API; `main.py` enruta cada petición al router de su contexto.
2. El router valida la entrada con un modelo de `modelos.py` y usa la conexión de `db.py` para ejecutar SQL parametrizado.
3. La respuesta sale serializada con un modelo Pydantic.

**Reglas**
- `movimientos.py` solo **consulta** el límite de `presupuestos`; no modifica sus datos ni su lógica.
- `resumen.py` no guarda el saldo en ninguna tabla: lo calcula (ingresos − gastos del mes) para tener una sola fuente de verdad.
- Ningún router abre conexiones por su cuenta: todo acceso a SQLite pasa por `db.py`.
