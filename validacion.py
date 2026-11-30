"""
Validación de los datos que llegan por la API (n8n u otros sistemas).

Cada función lanza DatoInvalido con un mensaje en español cuando un valor no
sirve; las rutas lo convierten en una respuesta 400. Así la base de datos solo
recibe valores con sentido para un inventario: sin precios negativos, sin
stock negativo y sin texto donde va un número.
"""

import math

# Tope de sentido común para una sola operación de inventario.
CANTIDAD_MAXIMA = 1_000_000
PAGINA_MAXIMA = 500


class DatoInvalido(ValueError):
    """Un valor enviado por el cliente no es válido (respuesta 400)."""


def cuerpo_json(request):
    """Devuelve el cuerpo JSON como diccionario o lanza DatoInvalido."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise DatoInvalido("El cuerpo debe ser un objeto JSON")
    return data


def numero(data, campo, *, requerido=True, entero=False, minimo=0,
           maximo=None, defecto=None):
    """Lee un número de `data`. Rechaza texto, booleanos, NaN e infinitos."""
    valor = data.get(campo)
    if valor is None:
        if requerido:
            raise DatoInvalido(f"Campo requerido: {campo}")
        return defecto
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        raise DatoInvalido(f"{campo} debe ser un número")
    if isinstance(valor, float) and not math.isfinite(valor):
        raise DatoInvalido(f"{campo} debe ser un número finito")
    if entero:
        if isinstance(valor, float) and not valor.is_integer():
            raise DatoInvalido(f"{campo} debe ser un número entero")
        valor = int(valor)
    if minimo is not None and valor < minimo:
        raise DatoInvalido(f"{campo} debe ser mayor o igual a {minimo}")
    if maximo is not None and valor > maximo:
        raise DatoInvalido(f"{campo} debe ser menor o igual a {maximo}")
    return valor


def texto(data, campo, *, requerido=True, max_len=200, defecto=""):
    """Lee un texto de `data`, sin espacios al inicio o al final."""
    valor = data.get(campo)
    if valor is None:
        if requerido:
            raise DatoInvalido(f"Campo requerido: {campo}")
        return defecto
    if not isinstance(valor, str):
        raise DatoInvalido(f"{campo} debe ser texto")
    valor = valor.strip()
    if requerido and not valor:
        raise DatoInvalido(f"{campo} no puede estar vacío")
    if len(valor) > max_len:
        raise DatoInvalido(f"{campo} admite como máximo {max_len} caracteres")
    return valor


def cantidad(data, campo="cantidad"):
    """Cantidad de unidades de una operación: entero entre 1 y CANTIDAD_MAXIMA."""
    return numero(data, campo, entero=True, minimo=1, maximo=CANTIDAD_MAXIMA)


def paginacion(args, *, defecto=100, maximo=PAGINA_MAXIMA):
    """Lee limit/offset de la query string y los acota a valores razonables."""
    try:
        limit = int(args.get("limit", defecto))
        offset = int(args.get("offset", 0))
    except (TypeError, ValueError):
        raise DatoInvalido("limit y offset deben ser números enteros")
    if offset < 0:
        raise DatoInvalido("offset debe ser mayor o igual a 0")
    return max(1, min(limit, maximo)), offset
