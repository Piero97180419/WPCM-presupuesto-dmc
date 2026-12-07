# ADR 0001 — Stack tecnológico de Presupuesto-DMC

- **Estado:** Propuesto
- **Fecha:** 2026-12-04
- **Revisado:** 2026-12-06 — la plataforma pasa a ser multiusuario, con inicio de sesión por usuario y contraseña.
- **Revisado:** 2026-12-06 — límite de peticiones en las rutas con credenciales (ADR-0004).

## Contexto
- El equipo sabe Python.
- Cada alumno ejecuta el sistema en su laptop, sin Docker ni servicios externos.
- La plataforma la usan **varios usuarios**. Cada uno inicia sesión con **usuario y contraseña** y solo ve y modifica sus propios datos.
- El número de usuarios simultáneos es bajo (decenas, no miles).
- Los agentes de IA deben poder leer, probar y modificar el sistema con comandos simples y reproducibles.

## Decisión
- **Lenguaje:** Python 3.11+.
- **Dependencias y entorno:** Poetry (package-mode = false, `.venv` dentro del proyecto).
- **API:** FastAPI, con Pydantic para validar los datos de entrada y salida.
- **Base de datos:** SQLite en modo WAL, en un solo archivo local y con SQL parametrizado. Cada tabla de datos lleva `usuario_id`.
- **Autenticación:**
  - El usuario se identifica con nombre de usuario y contraseña.
  - Las contraseñas se guardan con hash Argon2id (`argon2-cffi`), nunca en texto plano.
  - Al iniciar sesión, la API entrega un token opaco aleatorio (`secrets`). En la base solo se guarda el hash del token y su fecha de vencimiento.
  - El cliente envía el token en `Authorization: Bearer`.
- **Interfaz:** Streamlit, que guarda el token en la sesión de Streamlit.
- **Calidad:** pytest para las pruebas y ruff para el estilo.

## Consecuencias
**(+)**
- Se instala con `poetry install` y no necesita servidor de base de datos ni Docker.
- FastAPI y Pydantic generan validación y documentación OpenAPI automáticas, fáciles de leer para un agente.
- `TestClient` de FastAPI y SQLite en memoria permiten pruebas rápidas y aisladas, incluidas las de aislamiento entre usuarios.
- Todo es Python, así que hay un solo lenguaje para la API, la interfaz y las pruebas.
- El modo WAL deja que varios usuarios lean mientras otro escribe.
- Los tokens opacos no necesitan una clave secreta en `.env`. Cerrar sesión los revoca al momento, borrando su fila.
- Si roban la base, no se pueden usar sus tokens ni leer las contraseñas, porque de ambos solo se guarda el hash.

**(−)**
- SQLite acepta **un escritor a la vez**: alcanza para decenas de usuarios, pero si la concurrencia crece habrá que migrar a PostgreSQL.
- La autenticación es propia: no trae recuperación de contraseña ni verificación en dos pasos. Estas funciones se agregan aparte cuando hagan falta. El límite de intentos se agregó en ADR-0004.
- La contraseña viaja en el cuerpo de la petición: fuera de `localhost`, la API debe servirse con HTTPS.
- Cada consulta debe filtrar por `usuario_id`. Un olvido expone datos de otro usuario, así que cada endpoint necesita una prueba de aislamiento.
- Streamlit limita el diseño de la interfaz y no es adecuado para una aplicación pública compleja.
- FastAPI no trae ORM ni panel de administración.

## Alternativas consideradas
| Alternativa | Por qué no |
|---|---|
| **Django** (+ Django REST Framework) | Trae autenticación lista, pero también ORM, admin, plantillas y muchas convenciones que este sistema no usa. Eso es más superficie para que un agente la lea y modifique. La autenticación que necesitamos (usuario y contraseña) es pequeña. |
| **PostgreSQL** | Soporta mejor la concurrencia de varios usuarios, pero exige instalar y operar un servidor, o usar Docker, en cada laptop. Con decenas de usuarios basta SQLite en WAL. Se migra cuando la escritura concurrente sea un cuello de botella. |
| **JWT** (PyJWT) en lugar de token opaco | Exige guardar una clave secreta y no permite cerrar sesión de verdad sin mantener una lista de tokens revocados. Con un solo proceso y una sola base, consultar la sesión en SQLite es barato. |
| **Proveedor externo** (OAuth / Google, Auth0) | El requisito es usuario y contraseña propios, y un servicio externo rompe la restricción de no depender de servicios externos. |
| **bcrypt** en lugar de Argon2id | Es aceptable, pero Argon2id es lo que recomienda OWASP hoy y resiste mejor los ataques con GPU. |
| **Flask** | Es más simple, pero no trae validación tipada ni OpenAPI integradas como FastAPI con Pydantic. |
