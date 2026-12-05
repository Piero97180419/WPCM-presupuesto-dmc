# ADR 0002 — Estructura del sistema: monolito modular

- **Estado:** Propuesto
- **Fecha:** 2026-12-04

## Contexto
- ¿Presupuesto-DMC empieza como monolito modular (un proceso, módulos por contexto) o como microservicios (un proceso por contexto)?
- Contextos identificados: ingresos, gastos por categoría y saldo del mes.
- Restricciones de ADR-0001: Python, Poetry, SQLite local, sin Docker, se ejecuta en la laptop de cada alumno.

## Decisión
- **Monolito modular:** un solo proceso FastAPI con un paquete por contexto dentro de `app/` (ingresos, gastos, saldo).
- Una sola base SQLite; cada módulo es dueño de sus tablas y los demás acceden a ellas solo a través de la interfaz pública del módulo, no con SQL directo.
- Streamlit consume la API del monolito.

## Consecuencias
**(+)**
- Se ejecuta con un solo proceso y un solo comando, en línea con ADR-0001.
- Las llamadas entre módulos son llamadas a funciones: sin latencia de red ni fallos parciales.
- Transacciones SQLite que abarcan varios contextos cuando hace falta.
- Pruebas simples con `TestClient` y una base en memoria.
- Si un contexto lo necesita, se puede extraer como servicio más adelante gracias a sus límites claros.

**(−)**
- Los límites entre módulos no los impone la red: dependen de la disciplina del equipo y de las revisiones.
- Todo se despliega y escala junto; un fallo en un módulo afecta al proceso entero.
- Una base compartida facilita que un módulo lea tablas ajenas si no se vigila.

## Alternativas consideradas
| Alternativa | Por qué no |
|---|---|
| **Microservicios** (un proceso FastAPI y una SQLite por contexto) | Obliga a levantar varios procesos y puertos sin Docker, añade latencia, fallos parciales y consistencia entre bases sin transacciones. Su costo supera el beneficio para un presupuesto personal de un solo usuario. |
| **Monolito sin módulos** | Mezcla los contextos y dificulta mantenerlos o separarlos después. |
