"""Muestra un pedido leído directamente desde MongoDB (ms_orders.orders).

Sirve como evidencia de persistencia: el documento existe en la base de datos,
no solo en la respuesta HTTP. No imprime credenciales ni datos de contacto.

Uso (con el sistema corriendo):
    python scripts/ver_pedido.py PED-XXXXXXXX
    python scripts/ver_pedido.py            # el pedido más reciente
"""
import sys
from pathlib import Path
from pprint import pprint

RAIZ = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RAIZ / "backend"), str(RAIZ / "scripts")]

from common.config import PUERTOS, RUNTIME_DIR  # noqa: E402
import bootstrap  # noqa: E402

OCULTOS = {"contacto": 0, "direccion": 0, "user_id": 0, "idempotency_key": 0}

with bootstrap.cliente_admin(RUNTIME_DIR, PUERTOS["mongo"]) as cliente:
    coleccion = cliente.ms_orders.orders
    filtro = {"_id": sys.argv[1]} if len(sys.argv) > 1 else {}
    doc = coleccion.find_one(filtro, projection=OCULTOS, sort=[("creado_en", -1)])
    if not doc:
        raise SystemExit("No se encontró el pedido en ms_orders.orders")
    print(f"MongoDB 127.0.0.1:{PUERTOS['mongo']}  base: ms_orders  colección: orders")
    print(f"Total de pedidos en la colección: {coleccion.count_documents({})}\n")
    pprint(doc, sort_dicts=False, width=110)
