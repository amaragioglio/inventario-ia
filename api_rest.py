"""
API REST para Sistema de Inventario
Permite integración con otros sistemas
"""

from flask import Flask, jsonify, request
from flask_cors import CORS
import sqlite3
from datetime import datetime
from functools import wraps

import config
from local_api_auth import register_api_auth, token_is_valid
from validacion import (DatoInvalido, cantidad, cuerpo_json, numero,
                        paginacion, texto)

app = Flask(__name__)
if config.CORS_ORIGINS:
    CORS(app, origins=config.CORS_ORIGINS)

DATABASE = config.DATABASE
API_TOKEN = config.API_TOKEN
register_api_auth(app)  # token obligatorio en todo salvo /api/health y /api/docs


def _token_valido(cabecera):
    return token_is_valid(cabecera, API_TOKEN)


def require_token(f):
    """Decorador para requerir autenticación"""
    @wraps(f)
    def decorated(*args, **kwargs):
        if not _token_valido(request.headers.get('Authorization', '')):
            return jsonify({'error': 'No autorizado'}), 401

        return f(*args, **kwargs)

    return decorated

def get_db_connection():
    """Obtiene conexión a la base de datos.

    timeout=10: si otra petición está escribiendo, espera hasta 10 s en vez
    de fallar de inmediato. WAL permite leer mientras alguien escribe.
    """
    conn = sqlite3.connect(DATABASE, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def manejar_error(e):
    """Convierte una excepción en la respuesta HTTP adecuada."""
    if isinstance(e, DatoInvalido):
        return response_error(str(e), 400)
    if isinstance(e, sqlite3.OperationalError) and "locked" in str(e).lower():
        return response_error('Base de datos ocupada, intenta de nuevo', 503)
    app.logger.exception(e)
    return response_error('Error interno del servidor', 500)

def response_success(data, message=None, status=200):
    """Respuesta exitosa estándar"""
    return jsonify({
        'success': True,
        'data': data,
        'message': message
    }), status

def response_error(message, status=400):
    """Respuesta de error estándar"""
    return jsonify({
        'success': False,
        'error': message
    }), status

# ==================== ENDPOINTS - PRODUCTOS ====================

@app.route('/api/productos', methods=['GET'])
def get_productos():
    """
    GET /api/productos
    Obtiene todos los productos

    Query params:
    - categoria: Filtrar por categoría
    - stock_bajo: true/false - Solo productos con stock bajo
    - limit: Número de resultados (default: 100)
    - offset: Offset para paginación (default: 0)
    """
    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        # Construir query con filtros
        query = """
            SELECT p.*, pr.nombre as proveedor_nombre
            FROM productos p
            LEFT JOIN proveedores pr ON p.proveedor_id = pr.id
            WHERE 1=1
        """
        params = []

        # Filtro por categoría
        if request.args.get('categoria'):
            query += " AND p.categoria = ?"
            params.append(request.args.get('categoria'))

        # Filtro por stock bajo
        if request.args.get('stock_bajo') == 'true':
            query += " AND p.stock_actual <= p.stock_minimo"

        # Paginación
        limit, offset = paginacion(request.args)
        query += " LIMIT ? OFFSET ?"
        params += [limit, offset]

        cursor.execute(query, params)
        productos = [dict(row) for row in cursor.fetchall()]
        conn.close()

        return response_success(productos)

    except Exception as e:
        return manejar_error(e)

@app.route('/api/productos/<int:id>', methods=['GET'])
def get_producto(id):
    """
    GET /api/productos/{id}
    Obtiene un producto específico
    """
    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT p.*, pr.nombre as proveedor_nombre
            FROM productos p
            LEFT JOIN proveedores pr ON p.proveedor_id = pr.id
            WHERE p.id = ?
        """, (id,))

        producto = cursor.fetchone()
        conn.close()

        if producto:
            return response_success(dict(producto))
        else:
            return response_error('Producto no encontrado', 404)

    except Exception as e:
        return manejar_error(e)

@app.route('/api/productos', methods=['POST'])
@require_token
def create_producto():
    """
    POST /api/productos
    Crea un nuevo producto

    Body (JSON):
    {
        "codigo": "PROD001",
        "nombre": "Producto",
        "categoria": "Categoría",
        "precio_compra": 10.0,
        "precio_venta": 15.0,
        "stock_actual": 50,
        "stock_minimo": 10,
        "stock_maximo": 100,
        "proveedor_id": 1 (opcional)
    }
    """
    try:
        data = cuerpo_json(request)

        # Validaciones: tipos y rangos antes de tocar la base
        codigo = texto(data, 'codigo', max_len=50)
        nombre = texto(data, 'nombre')
        categoria = texto(data, 'categoria', requerido=False, defecto='General') or 'General'
        precio_compra = numero(data, 'precio_compra', minimo=0)
        precio_venta = numero(data, 'precio_venta', minimo=0)
        stock_actual = numero(data, 'stock_actual', requerido=False, entero=True, defecto=0)
        stock_minimo = numero(data, 'stock_minimo', requerido=False, entero=True, defecto=10)
        stock_maximo = numero(data, 'stock_maximo', requerido=False, entero=True, defecto=100)
        proveedor_id = numero(data, 'proveedor_id', requerido=False, entero=True, minimo=1)
        if stock_minimo > stock_maximo:
            raise DatoInvalido('stock_minimo no puede ser mayor que stock_maximo')

        conn = get_db_connection()
        cursor = conn.cursor()

        if proveedor_id is not None:
            cursor.execute("SELECT id FROM proveedores WHERE id = ?", (proveedor_id,))
            if not cursor.fetchone():
                conn.close()
                return response_error('Proveedor no encontrado', 400)

        # Verificar si ya existe
        cursor.execute("SELECT id FROM productos WHERE codigo = ?", (codigo,))
        if cursor.fetchone():
            conn.close()
            return response_error('Código de producto ya existe', 400)

        # Insertar
        cursor.execute("""
            INSERT INTO productos
            (codigo, nombre, categoria, precio_compra, precio_venta,
             stock_actual, stock_minimo, stock_maximo, proveedor_id,
             fecha_ingreso)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            codigo,
            nombre,
            categoria,
            precio_compra,
            precio_venta,
            stock_actual,
            stock_minimo,
            stock_maximo,
            proveedor_id,
            datetime.now().strftime('%Y-%m-%d')
        ))

        conn.commit()
        producto_id = cursor.lastrowid
        conn.close()

        return response_success({'id': producto_id}, 'Producto creado', 201)

    except Exception as e:
        return manejar_error(e)

@app.route('/api/productos/<int:id>', methods=['PUT'])
@require_token
def update_producto(id):
    """
    PUT /api/productos/{id}
    Actualiza un producto existente
    """
    try:
        data = cuerpo_json(request)

        # Validar cada campo que venga, con las mismas reglas que al crear
        validadores = {
            'nombre': lambda: texto(data, 'nombre'),
            'categoria': lambda: texto(data, 'categoria'),
            'precio_compra': lambda: numero(data, 'precio_compra', minimo=0),
            'precio_venta': lambda: numero(data, 'precio_venta', minimo=0),
            'stock_actual': lambda: numero(data, 'stock_actual', entero=True),
            'stock_minimo': lambda: numero(data, 'stock_minimo', entero=True),
            'stock_maximo': lambda: numero(data, 'stock_maximo', entero=True),
            'proveedor_id': lambda: numero(data, 'proveedor_id', entero=True, minimo=1),
            'fecha_vencimiento': lambda: texto(data, 'fecha_vencimiento', max_len=10),
            'dias_vida_util': lambda: numero(data, 'dias_vida_util', entero=True),
        }
        limpios = {campo: validar() for campo, validar in validadores.items() if campo in data}

        conn = get_db_connection()
        cursor = conn.cursor()

        # Verificar que existe
        cursor.execute("SELECT id FROM productos WHERE id = ?", (id,))
        if not cursor.fetchone():
            conn.close()
            return response_error('Producto no encontrado', 404)

        # Construir UPDATE dinámico
        campos_permitidos = [
            'nombre', 'categoria', 'precio_compra', 'precio_venta',
            'stock_actual', 'stock_minimo', 'stock_maximo', 'proveedor_id',
            'fecha_vencimiento', 'dias_vida_util'
        ]

        updates = []
        valores = []

        for campo in campos_permitidos:
            if campo in limpios:
                updates.append(f"{campo} = ?")
                valores.append(limpios[campo])

        if not updates:
            conn.close()
            return response_error('No hay campos para actualizar', 400)

        valores.append(id)
        query = f"UPDATE productos SET {', '.join(updates)} WHERE id = ?"

        cursor.execute(query, valores)
        conn.commit()
        conn.close()

        return response_success({'id': id}, 'Producto actualizado')

    except Exception as e:
        return manejar_error(e)

@app.route('/api/productos/<int:id>', methods=['DELETE'])
@require_token
def delete_producto(id):
    """
    DELETE /api/productos/{id}
    Elimina un producto
    """
    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("DELETE FROM productos WHERE id = ?", (id,))
        conn.commit()

        if cursor.rowcount == 0:
            conn.close()
            return response_error('Producto no encontrado', 404)

        conn.close()
        return response_success(None, 'Producto eliminado')

    except Exception as e:
        return manejar_error(e)

# ==================== ENDPOINTS - PROVEEDORES ====================

@app.route('/api/proveedores', methods=['GET'])
def get_proveedores():
    """GET /api/proveedores - Lista todos los proveedores"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM proveedores")
        proveedores = [dict(row) for row in cursor.fetchall()]
        conn.close()

        return response_success(proveedores)

    except Exception as e:
        return manejar_error(e)

@app.route('/api/proveedores', methods=['POST'])
@require_token
def create_proveedor():
    """POST /api/proveedores - Crea un nuevo proveedor"""
    try:
        data = cuerpo_json(request)
        nombre = texto(data, 'nombre')
        contacto = texto(data, 'contacto', requerido=False)
        telefono = texto(data, 'telefono', requerido=False, max_len=50)
        email = texto(data, 'email', requerido=False)
        direccion = texto(data, 'direccion', requerido=False)

        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("""
            INSERT INTO proveedores (nombre, contacto, telefono, email, direccion)
            VALUES (?, ?, ?, ?, ?)
        """, (
            nombre,
            contacto,
            telefono,
            email,
            direccion
        ))

        conn.commit()
        proveedor_id = cursor.lastrowid
        conn.close()

        return response_success({'id': proveedor_id}, 'Proveedor creado', 201)

    except Exception as e:
        return manejar_error(e)

# ==================== ENDPOINTS - MOVIMIENTOS ====================

@app.route('/api/movimientos', methods=['GET'])
def get_movimientos():
    """
    GET /api/movimientos
    Obtiene historial de movimientos

    Query params:
    - producto_id: Filtrar por producto
    - tipo: ENTRADA/SALIDA
    - fecha_desde: YYYY-MM-DD
    - fecha_hasta: YYYY-MM-DD
    - limit: default 50
    """
    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        query = """
            SELECT m.*, p.codigo as producto_codigo, p.nombre as producto_nombre
            FROM movimientos m
            JOIN productos p ON m.producto_id = p.id
            WHERE 1=1
        """
        params = []

        if request.args.get('producto_id'):
            query += " AND m.producto_id = ?"
            params.append(request.args.get('producto_id'))

        if request.args.get('tipo'):
            query += " AND m.tipo = ?"
            params.append(request.args.get('tipo').upper())

        if request.args.get('fecha_desde'):
            query += " AND m.fecha >= ?"
            params.append(request.args.get('fecha_desde'))

        if request.args.get('fecha_hasta'):
            query += " AND m.fecha <= ?"
            params.append(request.args.get('fecha_hasta'))

        limit, _ = paginacion(request.args, defecto=50)
        query += " ORDER BY m.fecha DESC LIMIT ?"
        params.append(limit)

        cursor.execute(query, params)
        movimientos = [dict(row) for row in cursor.fetchall()]
        conn.close()

        return response_success(movimientos)

    except Exception as e:
        return manejar_error(e)

@app.route('/api/movimientos', methods=['POST'])
@require_token
def create_movimiento():
    """
    POST /api/movimientos
    Registra un nuevo movimiento (entrada/salida)

    Body:
    {
        "producto_id": 1,
        "tipo": "ENTRADA|SALIDA",
        "cantidad": 10,
        "motivo": "Compra a proveedor"
    }
    """
    try:
        data = cuerpo_json(request)

        producto_id = numero(data, 'producto_id', entero=True, minimo=1)
        tipo = texto(data, 'tipo', max_len=10).upper()
        if tipo not in ('ENTRADA', 'SALIDA'):
            return response_error('Tipo debe ser ENTRADA o SALIDA', 400)
        unidades = cantidad(data)
        motivo = texto(data, 'motivo', requerido=False)

        conn = get_db_connection()
        cursor = conn.cursor()

        # Verificar que producto existe
        cursor.execute("SELECT stock_actual FROM productos WHERE id = ?", (producto_id,))
        if not cursor.fetchone():
            conn.close()
            return response_error('Producto no encontrado', 404)

        # Actualizar stock primero. En una SALIDA, la condición del WHERE
        # impide dejar el stock en negativo, incluso si llegan dos ventas a la vez.
        if tipo == 'ENTRADA':
            cursor.execute("UPDATE productos SET stock_actual = stock_actual + ? WHERE id = ?",
                           (unidades, producto_id))
        else:
            cursor.execute("UPDATE productos SET stock_actual = stock_actual - ? "
                           "WHERE id = ? AND stock_actual >= ?",
                           (unidades, producto_id, unidades))
            if cursor.rowcount == 0:
                conn.rollback()
                conn.close()
                return response_error('Stock insuficiente para esta salida', 400)

        cursor.execute("""
            INSERT INTO movimientos (producto_id, tipo, cantidad, motivo, fecha)
            VALUES (?, ?, ?, ?, ?)
        """, (
            producto_id,
            tipo,
            unidades,
            motivo,
            datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        ))
        movimiento_id = cursor.lastrowid

        conn.commit()
        conn.close()

        return response_success({'id': movimiento_id}, 'Movimiento registrado', 201)

    except Exception as e:
        return manejar_error(e)

# ==================== ENDPOINTS - ESTADÍSTICAS ====================

@app.route('/api/estadisticas', methods=['GET'])
def get_estadisticas():
    """
    GET /api/estadisticas
    Obtiene estadísticas generales del inventario
    """
    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        # Total de productos
        cursor.execute("SELECT COUNT(*) as total FROM productos")
        total_productos = cursor.fetchone()['total']

        # Productos con stock bajo
        cursor.execute("""
            SELECT COUNT(*) as total
            FROM productos
            WHERE stock_actual <= stock_minimo AND stock_actual > 0
        """)
        stock_bajo = cursor.fetchone()['total']

        # Productos agotados
        cursor.execute("SELECT COUNT(*) as total FROM productos WHERE stock_actual = 0")
        agotados = cursor.fetchone()['total']

        # Valor total del inventario
        cursor.execute("""
            SELECT SUM(stock_actual * precio_venta) as valor_total
            FROM productos
        """)
        valor_total = cursor.fetchone()['valor_total'] or 0

        # Movimientos hoy
        cursor.execute("""
            SELECT COUNT(*) as total
            FROM movimientos
            WHERE DATE(fecha) = DATE('now')
        """)
        movimientos_hoy = cursor.fetchone()['total']

        conn.close()

        return response_success({
            'total_productos': total_productos,
            'stock_bajo': stock_bajo,
            'agotados': agotados,
            'valor_total_inventario': round(valor_total, 2),
            'movimientos_hoy': movimientos_hoy
        })

    except Exception as e:
        return manejar_error(e)

# ==================== ENDPOINTS - SALUD ====================

@app.route('/api/health', methods=['GET'])
def health():
    """GET /api/health - Verifica que el API esté funcionando"""
    return response_success({
        'status': 'healthy',
        'timestamp': datetime.now().isoformat(),
        'version': '1.0.0'
    })

@app.route('/api/docs', methods=['GET'])
def docs():
    """GET /api/docs - Documentación del API"""
    documentacion = {
        'title': 'API REST - Sistema de Inventario',
        'version': '1.0.0',
        'base_url': request.host_url + 'api/',
        'autenticacion': {
            'tipo': 'Bearer Token',
            'header': 'Authorization: Bearer <token>',
            'nota': 'Requerido en todos los endpoints excepto /api/health y /api/docs'
        },
        'endpoints': {
            'productos': {
                'GET /api/productos': 'Listar productos',
                'GET /api/productos/{id}': 'Obtener producto',
                'POST /api/productos': 'Crear producto (requiere auth)',
                'PUT /api/productos/{id}': 'Actualizar producto (requiere auth)',
                'DELETE /api/productos/{id}': 'Eliminar producto (requiere auth)'
            },
            'proveedores': {
                'GET /api/proveedores': 'Listar proveedores',
                'POST /api/proveedores': 'Crear proveedor (requiere auth)'
            },
            'movimientos': {
                'GET /api/movimientos': 'Listar movimientos',
                'POST /api/movimientos': 'Registrar movimiento (requiere auth)'
            },
            'estadisticas': {
                'GET /api/estadisticas': 'Obtener estadísticas generales'
            },
            'utilidades': {
                'GET /api/health': 'Verificar salud del API',
                'GET /api/docs': 'Esta documentación'
            }
        }
    }

    return jsonify(documentacion)

# ==================== ENDPOINTS DE N8N / PEDIDOS ====================

from webhook_server import bp as webhooks_bp  # noqa: E402
app.register_blueprint(webhooks_bp)


@app.errorhandler(500)
def error_interno(_e):
    return response_error('Error interno del servidor', 500)


# ==================== INICIAR SERVIDOR ====================

def iniciar():
    print("=" * 60)
    print("API REST - Sistema de Inventario")
    print("=" * 60)
    print(f"Servidor: http://{config.API_HOST}:{config.API_PORT}")
    print(f"Documentacion: http://{config.API_HOST}:{config.API_PORT}/api/docs")
    if config.API_TOKEN_GENERADO:
        print("Token temporal (define API_TOKEN en .env para fijarlo):")
        print(f"  {API_TOKEN}")
    else:
        print("Token: el definido en API_TOKEN de tu archivo .env")
    print("=" * 60)
    try:
        from waitress import serve
        serve(app, host=config.API_HOST, port=config.API_PORT)
    except ImportError:
        app.run(host=config.API_HOST, port=config.API_PORT, debug=config.API_DEBUG)


if __name__ == '__main__':
    iniciar()
