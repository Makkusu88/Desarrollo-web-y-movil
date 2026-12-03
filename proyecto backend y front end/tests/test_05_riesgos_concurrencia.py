"""Riesgos de concurrencia y enumeración corregidos después de la Etapa 7:
reserva gRPC a medio aplicar, cupo de pedidos pendientes y bloqueo de login."""
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import httpx
from pymongo import MongoClient

from conftest import API, PUERTOS, RUNTIME_DIR, crear_pedido, login

from common.web import ahora  # noqa: E402
from inventory_service.grpc_server import recuperar_reservas  # noqa: E402


def test_email_inexistente_tambien_se_bloquea():
    """El 429 no debe revelar si la cuenta existe: un email que nadie registró se
    bloquea igual que uno registrado después de cinco intentos fallidos."""
    correo = f"nadie-{uuid.uuid4().hex[:8]}@cliente.test"
    cuerpo = {"email": correo, "password": "ClaveIncorrecta1"}
    estados = [httpx.post(f"{API}/auth/login", json=cuerpo, timeout=10).status_code for _ in range(5)]
    assert estados == [401] * 5
    assert httpx.post(f"{API}/auth/login", json=cuerpo, timeout=10).status_code == 429


def test_pedidos_simultaneos_respetan_cupo_de_pendientes(email_unico):
    """Ocho pedidos lanzados a la vez: el índice único de slots deja pasar como
    máximo tres, aunque todos hayan superado el conteo previo."""
    clave = "Pendientes2026"
    r = httpx.post(f"{API}/auth/register", json={"nombre": "Cupo Prueba", "email": email_unico,
                                                 "password": clave}, timeout=10)
    assert r.status_code == 201, r.text
    cabecera = login(email_unico, clave)

    def pedir(_):
        with httpx.Client(base_url=API, timeout=20) as cliente:
            return crear_pedido(cliente, cabecera, [{"product_id": 1, "option_id": "normal", "qty": 1}]).status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        estados = list(pool.map(pedir, range(8)))
    assert estados.count(201) == 3, estados
    assert all(e in (201, 409) for e in estados), estados

    with httpx.Client(base_url=API, timeout=20) as cliente:
        mios = cliente.get("/orders/me", headers=cabecera, params={"limit": 20}).json()["items"]
        pendientes = [p for p in mios if p["estado"] == "PENDIENTE_PAGO"]
        assert len(pendientes) == 3
        for p in pendientes:  # deja el stock como estaba
            cliente.post(f"/orders/{p['id']}/cancel", headers=cabecera)


def test_recuperacion_de_reserva_a_medio_aplicar():
    """Simula una caída de inventory a mitad de ReserveStock: un producto ya fue
    descontado (con su marca) y el otro no. La recuperación devuelve solo lo
    descontado, y ejecutarla de nuevo no devuelve stock dos veces."""
    cred = json.loads((RUNTIME_DIR / "mongo-admin.json").read_text(encoding="utf-8"))
    cliente = MongoClient(f"mongodb://127.0.0.1:{PUERTOS['mongo']}/?directConnection=true",
                          username=cred["usuario"], password=cred["clave"], authSource="admin",
                          serverSelectionTimeoutMS=5000, tz_aware=True)
    nombre = f"prueba_recuperacion_{uuid.uuid4().hex[:8]}"
    db = cliente[nombre]
    try:
        db.products.insert_many([{"_id": 1, "stock": 8, "reservas_aplicadas": ["PED-CAIDA"]},
                                 {"_id": 2, "stock": 5},
                                 {"_id": 3, "stock": 4, "reservas_aplicadas": ["PED-ACTIVA"]}])
        hace_rato = ahora() - timedelta(minutes=5)
        db.reservations.insert_many([
            {"_id": "PED-CAIDA", "status": "PENDING", "creado_en": hace_rato,
             "items": [{"product_id": 1, "qty": 2}, {"product_id": 2, "qty": 1}]},
            {"_id": "PED-ACTIVA", "status": "ACTIVE", "creado_en": hace_rato,
             "items": [{"product_id": 3, "qty": 1}]},
            {"_id": "PED-RECIENTE", "status": "PENDING", "creado_en": ahora(),
             "items": [{"product_id": 2, "qty": 1}]},
        ])

        assert recuperar_reservas(db) == 1
        assert recuperar_reservas(db) == 0  # idempotente
        stock = {p["_id"]: p["stock"] for p in db.products.find()}
        assert stock == {1: 10, 2: 5, 3: 4}  # solo se devuelve lo que tenía marca
        assert db.reservations.find_one({"_id": "PED-CAIDA"}) is None
        assert db.reservations.find_one({"_id": "PED-ACTIVA"})["status"] == "ACTIVE"
        assert db.reservations.find_one({"_id": "PED-RECIENTE"})["status"] == "PENDING"  # aún en curso
        assert all(not p.get("reservas_aplicadas") for p in db.products.find())
    finally:
        cliente.drop_database(nombre)
        cliente.close()
