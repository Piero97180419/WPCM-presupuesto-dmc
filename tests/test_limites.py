"""Pruebas del limitador de peticiones (app/limites.py, ADR-0004), con un reloj falso."""

import threading

import pytest

from app.limites import LimitadorDePeticiones, segundos_para_reintentar


class Reloj:
    def __init__(self):
        self.ahora = 1000.0

    def __call__(self):
        return self.ahora


@pytest.fixture
def reloj():
    return Reloj()


@pytest.fixture
def limitador(reloj):
    return LimitadorDePeticiones(maximo=30, ventana=60, reloj=reloj)


def test_permite_30_y_rechaza_la_31(limitador, reloj):
    for _ in range(30):
        assert limitador.intentar(["ip:1"]) is None
        reloj.ahora += 1
    assert limitador.intentar(["ip:1"]) == pytest.approx(30)  # la primera vence en 30 s


def test_la_ventana_se_desliza(limitador, reloj):
    for _ in range(30):
        limitador.intentar(["ip:1"])
    reloj.ahora += 59.9
    assert limitador.intentar(["ip:1"]) is not None
    reloj.ahora += 0.1
    assert limitador.intentar(["ip:1"]) is None


def test_una_peticion_rechazada_no_se_cuenta(limitador, reloj):
    for _ in range(30):
        limitador.intentar(["ip:1"])
    for _ in range(100):
        assert limitador.intentar(["ip:1"]) is not None
    reloj.ahora += 60
    for _ in range(30):
        assert limitador.intentar(["ip:1"]) is None


def test_si_una_clave_esta_llena_no_se_cuenta_en_las_demas(limitador):
    for _ in range(30):
        limitador.intentar(["ip:1"])
    for _ in range(5):
        assert limitador.intentar(["ip:1", "usuario:ana"]) is not None
    for _ in range(30):  # usuario:ana sigue en cero
        assert limitador.intentar(["ip:2", "usuario:ana"]) is None


def test_las_claves_son_independientes(limitador):
    for _ in range(30):
        limitador.intentar(["ip:1"])
    assert limitador.intentar(["ip:2"]) is None


def test_claves_repetidas_cuentan_una_vez(limitador):
    for _ in range(30):
        assert limitador.intentar(["ip:1", "ip:1"]) is None


def test_borra_las_claves_que_no_se_vuelven_a_usar(limitador, reloj):
    """Nombres de usuario inventados no deben quedar en memoria para siempre."""
    for numero in range(500):
        limitador.intentar([f"usuario:inventado{numero}"])
    assert len(limitador._peticiones) == 500
    reloj.ahora += 60
    limitador.intentar(["ip:1"])
    assert set(limitador._peticiones) == {"ip:1"}


def test_no_borra_claves_con_peticiones_vigentes(limitador, reloj):
    limitador.intentar(["ip:1"])
    reloj.ahora += 30
    limitador.intentar(["ip:2"])
    reloj.ahora += 31  # ip:1 vencida, ip:2 vigente
    limitador.intentar(["ip:3"])
    assert set(limitador._peticiones) == {"ip:2", "ip:3"}


def test_con_muchos_hilos_a_la_vez_solo_pasan_30():
    limitador = LimitadorDePeticiones(maximo=30, ventana=60)
    permitidas = []
    barrera = threading.Barrier(100)

    def pedir():
        barrera.wait()
        permitidas.append(limitador.intentar(["ip:1"]) is None)

    hilos = [threading.Thread(target=pedir) for _ in range(100)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    assert sum(permitidas) == 30


@pytest.mark.parametrize(("espera", "segundos"), [(0.01, 1), (1.0, 1), (29.2, 30), (60.0, 60)])
def test_segundos_para_reintentar(espera, segundos):
    assert segundos_para_reintentar(espera) == segundos
