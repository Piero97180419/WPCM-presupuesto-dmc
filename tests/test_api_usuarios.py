"""Pruebas de /salud, /usuarios y /sesiones (app/usuarios.py, app/main.py)."""

import hashlib
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import usuarios
from app.limites import LimitadorDePeticiones
from app.main import app
from tests.conftest import CONTRASENA, registrar_y_entrar

CREDENCIALES = {"nombre_usuario": "ana", "contrasena": CONTRASENA}


def test_salud_es_publica(cliente):
    respuesta = cliente.get("/salud")
    assert respuesta.status_code == 200
    assert respuesta.json() == {"estado": "ok"}


# --- POST /usuarios ----------------------------------------------------------------


def test_registrar_usuario(cliente):
    respuesta = cliente.post("/usuarios", json=CREDENCIALES)
    assert respuesta.status_code == 201
    datos = respuesta.json()
    assert datos["nombre_usuario"] == "ana"
    assert set(datos) == {"id", "nombre_usuario", "creado_en"}  # sin hash ni contraseña


def test_la_contrasena_se_guarda_solo_como_hash_argon2id(cliente, sql):
    cliente.post("/usuarios", json=CREDENCIALES)
    [(hash_guardado,)] = sql("SELECT hash_contrasena FROM usuario")
    assert hash_guardado.startswith("$argon2id$")
    assert CONTRASENA not in hash_guardado


def test_el_hasher_de_produccion_usa_argon2id_con_parametros_por_defecto():
    """conftest.py lo reemplaza por uno rápido en las pruebas de la API; aquí se revisa el real."""
    assert usuarios._hasher.type.name == "ID"
    assert usuarios._hasher.memory_cost >= 19 * 1024  # mínimo recomendado por OWASP para Argon2id


@pytest.mark.parametrize("nombre", ["ana", "ANA", " Ana "])
def test_nombre_de_usuario_repetido_da_409_sin_distinguir_mayusculas(cliente, nombre):
    cliente.post("/usuarios", json=CREDENCIALES)
    respuesta = cliente.post("/usuarios", json={"nombre_usuario": nombre, "contrasena": CONTRASENA})
    assert respuesta.status_code == 409


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"nombre_usuario": "ana", "contrasena": "corta"},
        {"nombre_usuario": "", "contrasena": CONTRASENA},
        {"nombre_usuario": "ana"},
        CREDENCIALES | {"id": 99},
    ],
)
def test_registro_invalido_da_422(cliente, cuerpo):
    assert cliente.post("/usuarios", json=cuerpo).status_code == 422


# --- POST /sesiones ----------------------------------------------------------------


def test_iniciar_sesion_devuelve_token_que_vence_en_24_horas(cliente):
    cliente.post("/usuarios", json=CREDENCIALES)
    respuesta = cliente.post("/sesiones", json=CREDENCIALES)
    assert respuesta.status_code == 201
    datos = respuesta.json()
    assert datos["tipo"] == "bearer"
    assert len(datos["token"]) >= 40
    expira = datetime.fromisoformat(datos["expira_en"])
    assert abs(expira - datetime.now(UTC) - timedelta(hours=24)) < timedelta(minutes=1)


def test_el_token_se_guarda_solo_como_hash(cliente, sql):
    cliente.post("/usuarios", json=CREDENCIALES)
    token = cliente.post("/sesiones", json=CREDENCIALES).json()["token"]
    [(token_hash,)] = sql("SELECT token_hash FROM sesion")
    assert token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert token not in token_hash


def test_iniciar_sesion_sin_distinguir_mayusculas(cliente):
    cliente.post("/usuarios", json=CREDENCIALES)
    respuesta = cliente.post("/sesiones", json={"nombre_usuario": "ANA", "contrasena": CONTRASENA})
    assert respuesta.status_code == 201


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"nombre_usuario": "ana", "contrasena": "otra-clave-larga"},
        {"nombre_usuario": "nadie", "contrasena": CONTRASENA},
    ],
)
def test_credenciales_incorrectas_dan_401_con_el_mismo_mensaje(cliente, cuerpo):
    """El mensaje no revela si el usuario existe."""
    cliente.post("/usuarios", json=CREDENCIALES)
    respuesta = cliente.post("/sesiones", json=cuerpo)
    assert respuesta.status_code == 401
    assert respuesta.json() == {"detail": "Usuario o contraseña incorrectos."}


def test_la_contrasena_distingue_espacios(cliente):
    cliente.post("/usuarios", json=CREDENCIALES)
    respuesta = cliente.post("/sesiones", json={"nombre_usuario": "ana", "contrasena": f" {CONTRASENA} "})
    assert respuesta.status_code == 401


# --- Token y usuario_actual ---------------------------------------------------------


def test_sin_token_da_401_con_www_authenticate(cliente):
    respuesta = cliente.get("/categorias")
    assert respuesta.status_code == 401
    assert respuesta.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize("cabecera", ["Bearer token-falso", "Basic YW5hOnNlY3JldG8=", "Bearer"])
def test_token_invalido_da_401(cliente, cabecera):
    assert cliente.get("/categorias", headers={"Authorization": cabecera}).status_code == 401


def test_sesion_vencida_da_401(cliente, ana, sql):
    sql("UPDATE sesion SET creada_en = '2020-01-01T00:00:00Z', expira_en = '2020-01-02T00:00:00Z'")
    assert cliente.get("/categorias", headers=ana).status_code == 401


def test_token_valido_da_acceso(cliente, ana):
    assert cliente.get("/categorias", headers=ana).status_code == 200


# --- DELETE /sesiones/actual -------------------------------------------------------


def test_cerrar_sesion_borra_la_sesion_y_el_token_deja_de_servir(cliente, ana, sql):
    assert cliente.delete("/sesiones/actual", headers=ana).status_code == 204
    assert sql("SELECT count(*) FROM sesion") == [(0,)]
    assert cliente.get("/categorias", headers=ana).status_code == 401
    assert cliente.delete("/sesiones/actual", headers=ana).status_code == 401


def test_cerrar_sesion_sin_token_da_401(cliente):
    assert cliente.delete("/sesiones/actual").status_code == 401


def test_cerrar_una_sesion_no_cierra_las_otras_del_mismo_usuario(cliente, ana):
    otra = cliente.post("/sesiones", json=CREDENCIALES).json()["token"]
    cliente.delete("/sesiones/actual", headers=ana)
    assert cliente.get("/categorias", headers={"Authorization": f"Bearer {otra}"}).status_code == 200


def test_cerrar_sesion_no_afecta_a_otro_usuario(cliente, ana, beto):
    assert cliente.delete("/sesiones/actual", headers=beto).status_code == 204
    assert cliente.get("/categorias", headers=ana).status_code == 200
    assert cliente.get("/categorias", headers=beto).status_code == 401


def test_cada_usuario_recibe_su_propio_token(cliente):
    ana = registrar_y_entrar(cliente, "ana")
    beto = registrar_y_entrar(cliente, "beto")
    assert ana != beto


# --- Límite de peticiones (ADR-0004) ---------------------------------------------------


def _desde_ip(ip: str) -> TestClient:
    """Cliente de la misma app que llega desde otra IP (la base ya la migró el fixture `cliente`)."""
    return TestClient(app, client=(ip, 50000))


def test_30_inicios_de_sesion_por_minuto_y_el_31_da_409_con_retry_after(cliente):
    cliente.post("/usuarios", json=CREDENCIALES)  # el registro también cuenta: 1 de 30
    for _ in range(29):
        assert cliente.post("/sesiones", json=CREDENCIALES).status_code == 201
    respuesta = cliente.post("/sesiones", json=CREDENCIALES)
    assert respuesta.status_code == 409
    assert respuesta.json()["detail"].startswith("Demasiadas peticiones: máximo 30 por minuto")
    assert 1 <= int(respuesta.headers["Retry-After"]) <= 60


def test_los_intentos_fallidos_tambien_cuentan(cliente):
    for _ in range(30):
        assert cliente.post("/sesiones", json={"nombre_usuario": "ana", "contrasena": "mala"}).status_code == 401
    assert cliente.post("/sesiones", json={"nombre_usuario": "ana", "contrasena": "mala"}).status_code == 409


def test_limite_por_ip_aunque_cambie_el_usuario(cliente):
    for numero in range(30):
        cliente.post("/sesiones", json={"nombre_usuario": f"u{numero}", "contrasena": "x"})
    assert cliente.post("/sesiones", json={"nombre_usuario": "otro", "contrasena": "x"}).status_code == 409
    assert _desde_ip("10.0.0.2").post("/sesiones", json={"nombre_usuario": "otro", "contrasena": "x"}).status_code == 401


def test_limite_por_usuario_aunque_cambie_la_ip(cliente):
    """Fuerza bruta contra una cuenta desde muchas IPs."""
    for numero in range(30):
        _desde_ip(f"10.0.0.{numero}").post("/sesiones", json={"nombre_usuario": "ana", "contrasena": "x"})
    respuesta = _desde_ip("10.0.1.1").post("/sesiones", json={"nombre_usuario": "ANA", "contrasena": "x"})
    assert respuesta.status_code == 409  # sin distinguir mayúsculas, como el nombre de usuario
    assert _desde_ip("10.0.1.1").post("/sesiones", json={"nombre_usuario": "beto", "contrasena": "x"}).status_code == 401


def test_el_registro_tambien_esta_limitado(cliente):
    for numero in range(30):
        assert cliente.post("/usuarios", json={"nombre_usuario": f"u{numero}", "contrasena": CONTRASENA}).status_code == 201
    respuesta = cliente.post("/usuarios", json={"nombre_usuario": "u99", "contrasena": CONTRASENA})
    assert respuesta.status_code == 409
    assert "Demasiadas peticiones" in respuesta.json()["detail"]


def test_el_limite_se_libera_al_pasar_el_minuto(cliente, monkeypatch):
    ahora = [0.0]
    monkeypatch.setattr(usuarios, "_limitador", LimitadorDePeticiones(reloj=lambda: ahora[0]))
    for _ in range(30):
        cliente.post("/sesiones", json=CREDENCIALES)
    assert cliente.post("/sesiones", json=CREDENCIALES).status_code == 409
    ahora[0] += 60
    assert cliente.post("/sesiones", json=CREDENCIALES).status_code == 401  # ya no 409: no existe el usuario


def test_las_rutas_con_token_no_tienen_este_limite(cliente, ana):
    """La pantalla Streamlit hace varias llamadas por clic y todos sus usuarios comparten su IP."""
    for _ in range(40):
        assert cliente.get("/categorias", headers=ana).status_code == 200


# --- Los errores 422 no devuelven lo recibido -------------------------------------------


@pytest.mark.parametrize(
    ("ruta", "cuerpo", "secreto"),
    [
        ("/usuarios", {"nombre_usuario": "ana", "contrasena": "corta77"}, "corta77"),
        ("/usuarios", {"nombre_usuario": "ana", "contrasena": "Z" * 129}, "Z" * 129),
        ("/sesiones", {"nombre_usuario": "ana", "contrasena": "Q" * 129}, "Q" * 129),
        ("/usuarios", {"nombre_usuario": "", "contrasena": "clave-secreta-123"}, "clave-secreta-123"),
    ],
)
def test_el_422_no_devuelve_la_contrasena(cliente, ruta, cuerpo, secreto):
    respuesta = cliente.post(ruta, json=cuerpo)
    assert respuesta.status_code == 422
    assert secreto not in respuesta.text
    for error in respuesta.json()["detail"]:
        assert "input" not in error
        assert {"type", "loc", "msg"} <= set(error)  # el resto del detalle se conserva


def test_el_422_sigue_indicando_el_campo(cliente):
    [error] = cliente.post("/usuarios", json={"nombre_usuario": "ana", "contrasena": "corta"}).json()["detail"]
    assert error["loc"] == ["body", "contrasena"]
    assert error["type"] == "too_short"


# --- Las sesiones vencidas se borran ------------------------------------------------------

VENCIDA = ("2020-01-01T00:00:00Z", "2020-01-02T00:00:00Z")


def test_usar_un_token_vencido_borra_su_sesion(cliente, ana, sql):
    sql("UPDATE sesion SET creada_en = ?, expira_en = ?", VENCIDA)
    assert cliente.get("/categorias", headers=ana).status_code == 401
    assert sql("SELECT count(*) FROM sesion") == [(0,)]


def test_iniciar_sesion_borra_las_vencidas_del_usuario_y_no_las_de_otros(cliente, ana, beto, sql):
    sql("UPDATE sesion SET creada_en = ?, expira_en = ?", VENCIDA)  # vence la de ana y la de beto
    cliente.post("/sesiones", json=CREDENCIALES)
    filas = sql("SELECT u.nombre_usuario, s.expira_en > '2021' FROM sesion s JOIN usuario u ON u.id = s.usuario_id")
    assert sorted(filas) == [("ana", 1), ("beto", 0)]  # la nueva de ana, y la vencida de beto sigue


def test_al_arrancar_se_borran_todas_las_sesiones_vencidas(cliente, ana, beto, sql):
    sql("UPDATE sesion SET creada_en = ?, expira_en = ? WHERE usuario_id = 2", VENCIDA)  # vence la de beto
    with TestClient(app):  # nuevo arranque de la API sobre la misma base
        pass
    assert sql("SELECT usuario_id FROM sesion") == [(1,)]
    assert cliente.get("/categorias", headers=ana).status_code == 200
