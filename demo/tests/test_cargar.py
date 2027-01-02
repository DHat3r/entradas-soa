import urllib.error
from datetime import UTC, datetime, timedelta

import pytest
from cargar import EVENTOS, INTENTOS, cargar, esperar

AHORA = datetime(2027, 1, 2, 15, 30, tzinfo=UTC)


class ApiFalsa:
    """Guarda los eventos en memoria y puede fallar una vez al asignar un validador."""

    def __init__(self) -> None:
        self.eventos: dict[str, dict] = {}
        self.asignaciones: list[str] = []
        self.caida = False

    def pedir(self, metodo: str, ruta: str, datos: dict | None = None):
        if ruta == "/interno/eventos":
            return list(self.eventos.values())
        if ruta == "/eventos":
            evento = {**datos, "id": str(len(self.eventos) + 1), "estado": "BORRADOR"}
            self.eventos[evento["id"]] = evento
            return evento
        evento_id, accion = ruta.split("/")[-2:]
        if accion == "validadores":
            if self.caida:
                raise error_http(404)
            self.asignaciones.append(evento_id)
        else:
            self.eventos[evento_id]["estado"] = "PUBLICADO"
        return {}


def error_http(codigo: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("http://prueba", codigo, "", None, None)


def test_publica_todos_con_validador_y_fecha_futura():
    api = ApiFalsa()
    assert cargar(api, "puerta@demo.cl", AHORA) == len(EVENTOS)
    assert all(evento["estado"] == "PUBLICADO" for evento in api.eventos.values())
    assert all(datetime.fromisoformat(e["fecha"]) > AHORA for e in api.eventos.values())
    assert api.asignaciones == list(api.eventos)


def test_cargar_dos_veces_no_duplica_ni_reasigna():
    api = ApiFalsa()
    cargar(api, "puerta@demo.cl", AHORA)
    assert cargar(api, "puerta@demo.cl", AHORA) == 0
    assert len(api.eventos) == len(api.asignaciones) == len(EVENTOS)


def test_retoma_una_carga_interrumpida():
    api = ApiFalsa()
    api.caida = True
    with pytest.raises(urllib.error.HTTPError):
        cargar(api, "puerta@demo.cl", AHORA)
    api.caida = False
    assert cargar(api, "puerta@demo.cl", AHORA) == len(EVENTOS)
    assert len(api.eventos) == len(EVENTOS)


def test_repone_los_eventos_que_ya_pasaron():
    api = ApiFalsa()
    cargar(api, "puerta@demo.cl", AHORA)
    assert cargar(api, "puerta@demo.cl", AHORA + timedelta(days=31)) == 3


def fallar_y_luego_responder(errores: list[Exception]):
    def accion():
        if errores:
            raise errores.pop(0)
        return "listo"

    return accion


def test_espera_a_que_los_servicios_respondan():
    pausas = []
    accion = fallar_y_luego_responder([ConnectionRefusedError(), error_http(504), error_http(429)])
    assert esperar(accion, pausas.append) == "listo"
    assert len(pausas) == 3


def test_no_insiste_con_una_clave_incorrecta():
    pausas = []
    with pytest.raises(urllib.error.HTTPError):
        esperar(fallar_y_luego_responder([error_http(401)]), pausas.append)
    assert pausas == []


def test_se_rinde_si_nunca_responden():
    with pytest.raises(ConnectionRefusedError):
        esperar(fallar_y_luego_responder([ConnectionRefusedError()] * INTENTOS), lambda _: None)
