# ADR 0004 — Límite de peticiones en las rutas con credenciales

- **Estado:** Aceptado
- **Fecha:** 2026-12-06

## Contexto
- La revisión de riesgos encontró que `POST /sesiones` y `POST /usuarios` no tenían ningún límite:
  - Se podían probar contraseñas sin freno (fuerza bruta), desde una IP o repartido entre muchas.
  - Cada petición calcula un Argon2id de 64 MiB. FastAPI atiende hasta 40 peticiones síncronas a la vez, así que
    una ráfaga podía ocupar unos 2.5 GiB y dejar la API sin servicio para todos.
- ADR-0001 dejaba el límite de intentos como pendiente.
- La API corre como un solo proceso en la laptop de cada alumno, sin Redis ni otros servicios (ADR-0001).
- La pantalla Streamlit es un solo servidor: todos sus usuarios llegan a la API desde la misma IP, y cada clic
  produce varias llamadas a la API.

## Decisión
- **Alcance:** solo las rutas que reciben credenciales, `POST /sesiones` y `POST /usuarios`. Las rutas con token
  no se limitan.
- **Límite:** como máximo **30 peticiones por minuto por IP y por nombre de usuario**, en ventana deslizante.
  Una petición cuenta en las dos claves (`ip:<ip>` y `usuario:<nombre>`, sin distinguir mayúsculas). Si alguna de
  las dos ya llegó a 30 en el último minuto, la petición se rechaza.
- **Qué cuenta:** todas las peticiones que llegan al endpoint, con o sin éxito. Las rechazadas por el límite no
  cuentan. Las que fallan la validación (422) tampoco, porque no llegan a calcular Argon2.
- **Respuesta al superar el límite:** **409** con `detail` "Demasiadas peticiones: máximo 30 por minuto por usuario
  y por IP. Intenta de nuevo en N s." y la cabecera `Retry-After: N`. El código 409 lo eligió el equipo.
- **Orden:** el límite se revisa antes de calcular Argon2, para no gastar memoria en peticiones rechazadas.
- **Implementación:** `app/limites.py`, `LimitadorDePeticiones`, en memoria, con un candado para los hilos de
  FastAPI. Una vez por minuto borra las claves sin peticiones vigentes, para que la memoria no crezca con nombres
  de usuario inventados.
- **IP:** se usa `request.client.host`. No se lee `X-Forwarded-For`, porque cualquiera podría falsificarlo.

## Consecuencias
**(+)**
- La fuerza bruta queda en 30 intentos por minuto por cuenta, aunque se reparta entre muchas IPs, y 30 por IP
  aunque cambie de cuenta.
- Limita cuánta memoria pueden ocupar los cálculos de Argon2 a la vez.
- No agrega dependencias ni servicios: es una clase de unas 60 líneas, con pruebas.
- La pantalla y los agentes no se ven afectados en el uso normal: las rutas con token no tienen límite.

**(−)**
- **409 no es el código estándar** para esto: lo es 429 (Too Many Requests). Un cliente distingue este 409 del de
  datos duplicados o presupuesto superado solo por el `detail` y por la cabecera `Retry-After`. Cambiar a 429 es
  una línea en `usuarios._verificar_limite`.
- Alguien puede bloquear a un usuario durante un minuto con 30 intentos fallidos contra su nombre. Se acepta,
  porque el bloqueo dura poco y frena la fuerza bruta.
- La cuenta vive en memoria: se pierde al reiniciar la API, y con varios procesos o réplicas cada uno lleva la suya,
  así que el límite real se multiplica. Si se escala, hay que mover la cuenta a un almacén compartido.
- Detrás de un proxy, todas las peticiones parecerían venir de la IP del proxy. Habría que configurar uvicorn
  (`--forwarded-allow-ips`) para confiar solo en ese proxy.
- Las rutas con token no tienen límite: un usuario autenticado podría hacer muchas peticiones. Son baratas (no
  calculan Argon2) y siempre se filtran por su `usuario_id`.

## Alternativas consideradas
| Alternativa | Por qué no |
|---|---|
| **Limitar todas las rutas** a 30 por minuto | Bloquearía la pantalla: todos sus usuarios comparten la IP de Streamlit y cada clic hace unas 5 llamadas. |
| **slowapi / limits** (librería) | Resuelve lo mismo con decoradores, pero suma una dependencia para un caso de dos rutas. El limitador propio es pequeño y está probado. |
| **Guardar los intentos en SQLite** | Sobreviviría a reinicios y serviría para varios procesos, pero agregaría una escritura por intento justo en la ruta que se quiere proteger de ráfagas. |
| **Bloquear la cuenta tras N fallos** (hasta que un administrador la libere) | No hay administrador ni recuperación de cuenta, y facilitaría dejar a alguien sin acceso a propósito. |
| **Responder 429** | Es el estándar, pero el equipo eligió 409. Queda anotado arriba como un cambio de una línea. |
