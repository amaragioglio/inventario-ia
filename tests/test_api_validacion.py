"""Tests de validación de la API: cada uno corresponde a un hallazgo de la
auditoría con ARTEX (2026-11-29). Si alguien quita una validación, falla.

Ejecuta:  python -m pytest
"""

import importlib
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TOKEN = "secreto-de-prueba-largo-123456"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def api(tmp_path, monkeypatch):
    ruta = str(tmp_path / "api.db")
    import config
    monkeypatch.setattr(config, "DATABASE", ruta)
    monkeypatch.setattr(config, "API_TOKEN", TOKEN)
    from database import Database
    Database(ruta)
    con = sqlite3.connect(ruta)
    con.execute("INSERT INTO proveedores (nombre) VALUES ('Prov')")
    con.execute("INSERT INTO productos (codigo, nombre, categoria, precio_compra, precio_venta, "
                "stock_actual, stock_minimo, stock_maximo) VALUES ('A1','Arroz','Abarrotes',1,2,10,5,50)")
    con.commit()
    con.close()
    import api_rest
    importlib.reload(api_rest)
    return api_rest.app.test_client(), ruta


def stock(ruta, pid=1):
    con = sqlite3.connect(ruta)
    valor = con.execute("SELECT stock_actual FROM productos WHERE id=?", (pid,)).fetchone()[0]
    con.close()
    return valor


def producto(**cambios):
    base = {"codigo": "N1", "nombre": "Leche", "precio_compra": 1.0, "precio_venta": 1.5}
    base.update(cambios)
    return base


# --- Bug #16: la API debe poder leer la base (se rompió en un merge) ---
@pytest.mark.parametrize("ruta", ["/api/productos", "/api/proveedores",
                                  "/api/movimientos", "/api/estadisticas"])
def test_endpoints_de_lectura_responden_200(api, ruta):
    c, _ = api
    assert c.get(ruta, headers=AUTH).status_code == 200


# --- Hallazgo #17: una salida no puede dejar el stock en negativo ---
def test_salida_mayor_al_stock_se_rechaza(api):
    c, ruta = api
    r = c.post("/api/movimientos", headers=AUTH,
               json={"producto_id": 1, "tipo": "SALIDA", "cantidad": 999999})
    assert r.status_code == 400
    assert stock(ruta) == 10


def test_salida_valida_descuenta_stock(api):
    c, ruta = api
    r = c.post("/api/movimientos", headers=AUTH,
               json={"producto_id": 1, "tipo": "SALIDA", "cantidad": 4})
    assert r.status_code == 201
    assert stock(ruta) == 6


@pytest.mark.parametrize("cantidad", [-5, 0, 2.5, "10", None, True])
def test_cantidad_invalida_se_rechaza(api, cantidad):
    c, ruta = api
    r = c.post("/api/movimientos", headers=AUTH,
               json={"producto_id": 1, "tipo": "ENTRADA", "cantidad": cantidad})
    assert r.status_code == 400
    assert stock(ruta) == 10


# --- Hallazgos #18 y #19: precios inválidos al crear y al editar ---
@pytest.mark.parametrize("precio", [-5, "abc", None, float("inf")])
def test_crear_producto_con_precio_invalido_se_rechaza(api, precio):
    c, _ = api
    r = c.post("/api/productos", headers=AUTH, json=producto(precio_venta=precio))
    assert r.status_code == 400


def test_crear_producto_valido(api):
    c, _ = api
    assert c.post("/api/productos", headers=AUTH, json=producto()).status_code == 201


@pytest.mark.parametrize("cambios", [{"precio_compra": -1}, {"precio_venta": "abc"},
                                     {"precio_venta": None}, {"stock_actual": -3},
                                     {"nombre": ""}])
def test_editar_producto_con_datos_invalidos_se_rechaza(api, cambios):
    c, _ = api
    r = c.put("/api/productos/1", headers=AUTH, json=cambios)
    assert r.status_code == 400


def test_cuerpo_que_no_es_objeto_json_da_400_no_500(api):
    c, _ = api
    r = c.post("/api/productos", headers=AUTH, data="no es json",
               content_type="application/json")
    assert r.status_code == 400


# --- Hallazgo #20: proveedores sin nombre ---
@pytest.mark.parametrize("nombre", ["", "   ", 123])
def test_proveedor_sin_nombre_valido_se_rechaza(api, nombre):
    c, _ = api
    assert c.post("/api/proveedores", headers=AUTH, json={"nombre": nombre}).status_code == 400


# --- Hallazgo #11: paginación acotada ---
def test_limit_negativo_no_vuelca_toda_la_tabla(api):
    c, ruta = api
    con = sqlite3.connect(ruta)
    for i in range(600):
        con.execute("INSERT INTO movimientos (producto_id, tipo, cantidad, fecha) "
                    "VALUES (1, 'ENTRADA', 1, '2026-01-01')")
    con.commit()
    con.close()
    for limit in ("-1", "100000"):
        datos = c.get(f"/api/movimientos?limit={limit}", headers=AUTH).get_json()["data"]
        assert 1 <= len(datos) <= 500


def test_limit_no_numerico_da_400(api):
    c, _ = api
    assert c.get("/api/productos?limit=abc", headers=AUTH).status_code == 400


# --- Hallazgo #12: webhook de n8n con cantidad inválida ---
def test_webhook_rechaza_cantidad_negativa(api):
    c, _ = api
    r = c.post("/webhook/stock-bajo", headers=AUTH,
               json={"accion": "crear_pedido", "producto_id": 1, "cantidad_sugerida": -5})
    assert r.status_code == 400


# --- Hallazgo #13: el .env no acepta saltos de línea ---
def test_env_store_rechaza_saltos_de_linea(tmp_path):
    import env_store
    ruta = tmp_path / ".env"
    ruta.write_text("API_HOST=127.0.0.1\n", encoding="utf-8")
    with pytest.raises(ValueError):
        env_store.guardar({"AI_API_KEY": "x\nAPI_HOST=0.0.0.0"}, ruta=ruta)
    assert "0.0.0.0" not in ruta.read_text(encoding="utf-8")
