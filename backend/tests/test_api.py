"""La forma de las respuestas, sin base de datos."""

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import CodigoError, ErrorNegocio
from app.main import create_app
from app.shared.ids import id_pedido


def _cliente() -> TestClient:
    app = create_app(Settings(entorno="pruebas"))

    @app.get("/_prueba/errores/stock")  # tres segmentos: no choca con /{coleccion}/{id}
    async def _stock() -> None:
        raise ErrorNegocio(CodigoError.STOCK_INSUFICIENTE, "Sin stock", sku="P002", disponible=3)

    return TestClient(app)


def test_salud_responde_y_trae_id_de_peticion() -> None:
    with _cliente() as c:
        r = c.get("/salud", headers={"X-Request-ID": "abc"})
    assert r.status_code == 200
    assert r.json() == {"estado": "ok"}
    assert r.headers["X-Request-ID"] == "abc"


def test_error_de_negocio_trae_codigo_y_datos() -> None:
    with _cliente() as c:
        r = c.get("/_prueba/errores/stock")
    assert r.status_code == 409
    assert r.json() == {
        "error": {
            "codigo": "stock_insuficiente",
            "mensaje": "Sin stock",
            "datos": {"sku": "P002", "disponible": 3},
        }
    }


def test_ruta_inexistente_es_not_found() -> None:
    with _cliente() as c:
        r = c.get("/no/existe/esta-ruta")
    assert r.status_code == 404
    assert r.json()["error"]["codigo"] == "not_found"


def test_id_de_pedido_tiene_formato_y_no_colisiona() -> None:
    # 8 p. m. del 20 en Colombia, aunque en UTC ya sea 21
    ahora = datetime(2026, 10, 21, 1, tzinfo=UTC)
    ids = {id_pedido(ahora) for _ in range(500)}
    assert all(i.startswith("OC-261020-") and len(i) == 14 for i in ids)
    assert len(ids) > 490  # 32^4 combinaciones en el mismo segundo


def test_cors_permite_las_cabeceras_que_usa_el_frontend() -> None:
    with _cliente() as c:
        r = c.options(
            "/clientes/x",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "PUT",
                "Access-Control-Request-Headers": (
                    "authorization,content-type,if-match,idempotency-key"
                ),
            },
        )
    assert r.status_code == 200
    assert r.headers["access-control-allow-credentials"] == "true"
