"""Tests del script de datos de prueba: nunca debe vaciar una base con datos
sin confirmación, y siempre deja una copia de seguridad antes de borrar.

Corre el script de verdad (como lo haría una persona) contra una base
temporal, nunca contra inventario.db.

Ejecuta:  python -m pytest
"""

import os
import sqlite3
import subprocess
import sys

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(RAIZ, "generar_datos_prueba.py")


def correr(ruta_db, *args, teclado=""):
    entorno = dict(os.environ, INVENTARIO_DB=str(ruta_db), PYTHONIOENCODING="utf-8")
    return subprocess.run(
        [sys.executable, SCRIPT, *args],
        input=teclado, capture_output=True, text=True, encoding="utf-8",
        cwd=RAIZ, env=entorno, timeout=120,
    )


def contar(ruta_db, tabla):
    con = sqlite3.connect(ruta_db)
    n = con.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0]
    con.close()
    return n


@pytest.fixture
def base_real(tmp_path):
    """Una base que simula un comercio con datos reales."""
    ruta = tmp_path / "inventario.db"
    sys.path.insert(0, RAIZ)
    from database import Database
    Database(str(ruta))
    con = sqlite3.connect(ruta)
    con.execute("INSERT INTO proveedores (nombre) VALUES ('Mi proveedor de verdad')")
    con.execute("INSERT INTO productos (codigo, nombre, categoria, precio_compra, precio_venta, "
                "stock_actual, stock_minimo, stock_maximo) VALUES ('R1','Arroz real','Abarrotes',1,2,10,5,50)")
    con.commit()
    con.close()
    return ruta


def respaldos(carpeta):
    return sorted(p for p in carpeta.iterdir() if "-respaldo-" in p.name)


def test_base_vacia_genera_datos_sin_preguntar(tmp_path):
    ruta = tmp_path / "nueva.db"
    resultado = correr(ruta)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert contar(ruta, "productos") > 0
    assert respaldos(tmp_path) == []  # nada que respaldar


def test_sin_confirmar_no_borra_nada(base_real):
    resultado = correr(base_real, teclado="no\n")
    assert resultado.returncode == 1
    assert "Cancelado" in resultado.stdout
    assert contar(base_real, "productos") == 1
    assert respaldos(base_real.parent) == []


def test_sin_teclado_no_borra_nada(base_real):
    # Lanzado desde otro programa, sin nadie que escriba: cancela.
    resultado = correr(base_real, teclado="")
    assert resultado.returncode == 1
    assert contar(base_real, "productos") == 1


def test_cuenta_todas_las_tablas_no_solo_productos(tmp_path):
    # Antes solo se miraba productos: una base con proveedores pero sin
    # productos se vaciaba sin preguntar.
    ruta = tmp_path / "inventario.db"
    sys.path.insert(0, RAIZ)
    from database import Database
    Database(str(ruta))
    con = sqlite3.connect(ruta)
    con.execute("INSERT INTO proveedores (nombre) VALUES ('Solo un proveedor')")
    con.commit()
    con.close()
    resultado = correr(ruta, teclado="")
    assert resultado.returncode == 1
    assert contar(ruta, "proveedores") == 1


def test_confirmando_guarda_copia_antes_de_borrar(base_real):
    resultado = correr(base_real, teclado="BORRAR\n")
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    copias = respaldos(base_real.parent)
    assert len(copias) == 1
    con = sqlite3.connect(copias[0])
    nombre = con.execute("SELECT nombre FROM productos").fetchone()[0]
    con.close()
    assert nombre == "Arroz real"  # la copia tiene los datos de antes


def test_forzar_tambien_guarda_copia(base_real):
    resultado = correr(base_real, "--forzar")
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert len(respaldos(base_real.parent)) == 1
