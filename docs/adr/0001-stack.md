# ADR 0001 — Stack tecnológico de Presupuesto-DMC

- **Estado:** Propuesto
- **Fecha:** 2026-12-04

## Contexto
- El equipo sabe Python.
- Cada alumno ejecuta el sistema en su laptop, sin Docker ni servicios externos.
- Los agentes de IA deben poder leer, probar y modificar el sistema con comandos simples y reproducibles.

## Decisión
- **Lenguaje:** Python 3.11+.
- **Dependencias y entorno:** Poetry (package-mode = false, `.venv` dentro del proyecto).
- **API:** FastAPI, con Pydantic para validar los datos de entrada y salida.
- **Base de datos:** SQLite (un solo archivo local y SQL parametrizado).
- **Interfaz:** Streamlit.
- **Calidad:** pytest para las pruebas y ruff para el estilo.

## Consecuencias
**(+)**
- Se instala con `poetry install` y no necesita servidor de base de datos ni Docker.
- FastAPI y Pydantic generan validación y documentación OpenAPI automáticas, fáciles de leer para un agente.
- `TestClient` de FastAPI y SQLite en memoria permiten pruebas rápidas y aisladas.
- Todo es Python, así que hay un solo lenguaje para la API, la interfaz y las pruebas.

**(−)**
- SQLite admite poca concurrencia de escritura y no sirve para varios usuarios en producción.
- Streamlit limita el diseño de la interfaz y no es adecuado para una aplicación pública compleja.
- FastAPI no trae ORM, autenticación ni panel de administración: hay que resolverlos aparte si hacen falta.

## Alternativas consideradas
| Alternativa | Por qué no |
|---|---|
| **Django** (+ Django REST Framework) | Es más pesado y tiene más convenciones y código generado. Su ORM, admin y autenticación sobran para un presupuesto personal y agregan más superficie para que un agente la lea y modifique. |
| **PostgreSQL** | Exige instalar y operar un servidor, o usar Docker, en cada laptop. Su mayor concurrencia y sus funciones avanzadas no son necesarias para un solo usuario. Se puede migrar más adelante si el sistema pasa a ser multiusuario. |
| **Flask** | Es más simple, pero no trae validación tipada ni OpenAPI integradas como FastAPI con Pydantic. |
