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
