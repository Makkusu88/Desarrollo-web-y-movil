"""Muestra un producto leído directamente desde MongoDB (ms_inventory.products).

Sirve como evidencia de persistencia del catálogo y del stock, incluidos los
productos dados de baja (baja lógica). No imprime credenciales.

Uso (con el sistema corriendo):
    python scripts/ver_producto.py 12
"""
import sys
from pathlib import Path
from pprint import pprint

RAIZ = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RAIZ / "backend"), str(RAIZ / "scripts")]

from common.config import PUERTOS, RUNTIME_DIR  # noqa: E402
import bootstrap  # noqa: E402

if len(sys.argv) != 2 or not sys.argv[1].isdigit():
    raise SystemExit("Uso: python scripts/ver_producto.py <id_numérico>")

with bootstrap.cliente_admin(RUNTIME_DIR, PUERTOS["mongo"]) as cliente:
    coleccion = cliente.ms_inventory.products
    doc = coleccion.find_one({"_id": int(sys.argv[1])})
    if not doc:
        raise SystemExit("No se encontró el producto en ms_inventory.products")
    print(f"MongoDB 127.0.0.1:{PUERTOS['mongo']}  base: ms_inventory  colección: products")
    print(f"Documentos en la colección (incluye bajas): {coleccion.count_documents({})}\n")
    pprint(doc, sort_dicts=False, width=110)
