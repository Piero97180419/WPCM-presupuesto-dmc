# ADR 0002 — Estructura del sistema: monolito modular

- **Estado:** Propuesto
- **Fecha:** 2026-12-04
- **Revisado:** 2026-12-06 — los contextos se alinean con `docs/arquitectura.md` y se agrega el contexto `usuarios` (ADR 0001: multiusuario).

## Contexto
- ¿Presupuesto-DMC empieza como monolito modular (un proceso, módulos por contexto) o como microservicios (un proceso por contexto)?
- Contextos identificados a partir de las historias de usuario:
  - **usuarios:** cuentas, inicio y cierre de sesión.
  - **categorías:** grupos de ingreso o de gasto.
  - **presupuestos:** límite mensual por categoría de gasto.
  - **movimientos:** ingresos y gastos.
  - **resumen:** saldo del mes y gasto por categoría. Es una vista de solo lectura, no un contexto con datos propios.
- Restricciones de ADR-0001: Python, Poetry, SQLite local, sin Docker, se ejecuta en la laptop de cada alumno, varios usuarios con inicio de sesión.

## Decisión
- **Monolito modular:** un solo proceso FastAPI con un módulo por contexto dentro de `app/`. Cada módulo empieza como un archivo; si crece, se convierte en un paquete `app/<contexto>/` sin cambiar su interfaz pública.

  | Módulo | Dueño de las tablas | Interfaz pública para otros módulos |
  |---|---|---|
  | `app/usuarios.py` | `usuario`, `sesion` | Dependencia `usuario_actual` (valida el token y devuelve el usuario) |
  | `app/categorias.py` | `categoria` | `obtener_categoria(usuario_id, id)` |
  | `app/presupuestos.py` | `presupuesto` | `limite_de(usuario_id, categoria_id, mes)` |
  | `app/movimientos.py` | `movimiento` | `totales_del_mes(usuario_id, mes)`, `gasto_por_categoria(usuario_id, mes)` |
  | `app/resumen.py` | ninguna | Solo expone endpoints de lectura |

- **Módulos compartidos:** `app/modelos.py` (contratos Pydantic) y `app/db.py` (conexión y transacciones). No contienen reglas de negocio.
- **Una sola base SQLite.** Cada módulo escribe y consulta solo sus tablas. Los demás acceden a esos datos solo con su interfaz pública, nunca con SQL directo.
- **Las claves foráneas sí pueden cruzar módulos:** son integridad declarada en el esquema, no acceso a datos desde el código.
- **Aislamiento por usuario:** todo endpoint, salvo registro e inicio de sesión, recibe `usuario_actual` y filtra cada consulta por `usuario_id`. Un recurso de otro usuario responde 404, como si no existiera.
- Streamlit consume la API del monolito.

## Consecuencias
**(+)**
- Se ejecuta con un solo proceso y un solo comando, en línea con ADR-0001.
- Las llamadas entre módulos son llamadas a funciones: sin latencia de red ni fallos parciales.
- Hay transacciones SQLite que abarcan varios contextos cuando hace falta. Por ejemplo, validar el presupuesto e insertar el gasto ocurren en la misma transacción.
- La autenticación vive en un solo módulo y los demás la reciben como dependencia, sin repetirla.
- Pruebas simples con `TestClient` y una base en memoria.
- Si un contexto lo necesita, se puede extraer como servicio más adelante gracias a sus límites claros.

**(−)**
- Los límites entre módulos no los impone la red: dependen de la disciplina del equipo y de las revisiones.
- Filtrar por `usuario_id` también es disciplina: cada endpoint necesita una prueba que demuestre que un usuario no ve ni modifica datos de otro.
- Todo se despliega y escala junto; un fallo en un módulo afecta al proceso entero.
- Una base compartida facilita que un módulo lea tablas ajenas si no se vigila.

## Alternativas consideradas
| Alternativa | Por qué no |
|---|---|
| **Microservicios** (un proceso FastAPI y una SQLite por contexto) | Obliga a levantar varios procesos y puertos sin Docker, añade latencia, fallos parciales y consistencia entre bases sin transacciones. Además, cada servicio tendría que validar los tokens. Su costo supera el beneficio para decenas de usuarios. |
| **Un paquete por contexto desde el inicio** (`app/<contexto>/router.py`, `servicio.py`, `repositorio.py`) | Hoy cada contexto cabe en un archivo. Partirlo en capas añade archivos casi vacíos. Se hace cuando un contexto crezca. |
| **Monolito sin módulos** | Mezcla los contextos y dificulta mantenerlos o separarlos después. |
| **Contextos ingresos / gastos / saldo** (versión anterior de este ADR) | Ingresos y gastos comparten tabla, reglas y endpoint, y solo se diferencian en `tipo`. Separarlos duplica código. "Saldo" es un cálculo de solo lectura, no un contexto con datos. |
