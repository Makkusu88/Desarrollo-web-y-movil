import threading
from concurrent import futures
from datetime import timedelta

import grpc
from pymongo.errors import DuplicateKeyError

from common.config import PUERTOS
from common.web import ahora, log
from grpc_gen import inventory_pb2 as pb
from grpc_gen import inventory_pb2_grpc as pb_grpc

AUTORIZADOS = {
    "QuoteItems": {"orders"},
    "ReserveStock": {"orders"},
    "ReleaseReservation": {"orders"},
    "CommitReservation": {"orders"},
}
MAX_ITEMS = 20
MAX_CANTIDAD = 10


def _autorizar(context: grpc.ServicerContext, metodo: str):
    cn = [v.decode() for v in context.auth_context().get("x509_common_name", [])]
    if not cn or cn[0] not in AUTORIZADOS[metodo]:
        log("inventory", "grpc_denegado", metodo=metodo, cn=cn)
        context.abort(grpc.StatusCode.PERMISSION_DENIED, "Identidad de servicio no autorizada")


class InventoryServicer(pb_grpc.InventoryServiceServicer):
    def __init__(self, db):
        self.db = db

    def QuoteItems(self, request, context):
        _autorizar(context, "QuoteItems")
        if not 1 <= len(request.items) <= MAX_ITEMS:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, f"El pedido debe tener entre 1 y {MAX_ITEMS} líneas")
        lineas, subtotal = [], 0
        for item in request.items:
            if not 1 <= item.qty <= MAX_CANTIDAD:
                context.abort(grpc.StatusCode.INVALID_ARGUMENT, f"Cantidad fuera de rango (1-{MAX_CANTIDAD})")
            prod = self.db.products.find_one({"_id": item.product_id, "eliminado": {"$ne": True}})
            if not prod or not prod.get("disponible"):
                context.abort(grpc.StatusCode.FAILED_PRECONDITION, f"Producto {item.product_id} no disponible")
            pers = self.db.customization.find_one({"_id": prod["categoria"]}) or {"opciones": [], "extras": []}
            opciones = {o["id"]: o for o in pers["opciones"]}
            opcion = opciones.get(item.option_id) if item.option_id else (pers["opciones"] or [None])[0]
            if pers["opciones"] and opcion is None:
                context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Opción no válida para el producto")
            extras_validos = {e["id"]: e for e in pers["extras"]}
            unitario = prod["precio"] + (opcion["precio"] if opcion else 0)
            descripcion_extras = []
            vistos = set()
            for ex in item.extras:
                extra = extras_validos.get(ex.extra_id)
                if extra is None or ex.extra_id in vistos or not 0 <= ex.qty <= extra.get("max", 5):
                    context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Extra no válido")
                vistos.add(ex.extra_id)
                if ex.qty:
                    unitario += extra["precio"] * ex.qty
                    descripcion_extras.append(f"{extra['nombre']} x{ex.qty}")
            total_linea = unitario * item.qty
            subtotal += total_linea
            lineas.append(pb.QuotedLine(product_id=prod["_id"], nombre=prod["nombre"],
                                        opcion=opcion["nombre"] if opcion else "", extras=descripcion_extras,
                                        qty=item.qty, unit_price=unitario, line_total=total_linea))
        return pb.QuoteResponse(lines=lineas, subtotal=subtotal)

    def ReserveStock(self, request, context):
        _autorizar(context, "ReserveStock")
        if not request.order_id or not 1 <= len(request.items) <= MAX_ITEMS:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Reserva inválida")
        cantidades: dict[int, int] = {}
        for it in request.items:
            cantidades[it.product_id] = cantidades.get(it.product_id, 0) + it.qty

        # 1) El documento de reserva actúa como candado de idempotencia.
        try:
            self.db.reservations.insert_one({"_id": request.order_id, "status": "PENDING",
                                             "items": [{"product_id": p, "qty": q} for p, q in cantidades.items()],
                                             "creado_en": ahora()})
        except DuplicateKeyError:
            existente = self.db.reservations.find_one({"_id": request.order_id})
            return pb.ReservationResponse(order_id=request.order_id, status=existente["status"])

        # 2) Descuento atómico por producto. El mismo update deja la marca
        #    reservas_aplicadas = order_id en el documento del producto, así que
        #    descuento y marca ocurren juntos o no ocurren. Si el proceso cae a
        #    mitad del ciclo, recuperar_reservas() sabe exactamente qué revertir.
        for producto_id, qty in cantidades.items():
            res = self.db.products.update_one(
                {"_id": producto_id, "eliminado": {"$ne": True}, "stock": {"$gte": qty},
                 "reservas_aplicadas": {"$ne": request.order_id}},
                {"$inc": {"stock": -qty}, "$push": {"reservas_aplicadas": request.order_id}})
            if res.modified_count == 0:
                revertir_reserva(self.db, request.order_id, cantidades)
                self.db.reservations.delete_one({"_id": request.order_id, "status": "PENDING"})
                nombre = (self.db.products.find_one({"_id": producto_id}, {"nombre": 1}) or {}).get("nombre", producto_id)
                context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, f"Stock insuficiente para {nombre}")

        # 3) Solo pasa a ACTIVE si sigue PENDING (la recuperación no la reclamó).
        activada = self.db.reservations.update_one({"_id": request.order_id, "status": "PENDING"},
                                                   {"$set": {"status": "ACTIVE"}})
        if activada.modified_count == 0:
            revertir_reserva(self.db, request.order_id, cantidades)
            context.abort(grpc.StatusCode.ABORTED, "La reserva no pudo completarse, reintenta")
        quitar_marcas(self.db, request.order_id, cantidades)
        return pb.ReservationResponse(order_id=request.order_id, status="ACTIVE")

    def ReleaseReservation(self, request, context):
        _autorizar(context, "ReleaseReservation")
        reserva = self.db.reservations.find_one_and_update(
            {"_id": request.order_id, "status": {"$in": ["ACTIVE", "COMMITTED"]}},
            {"$set": {"status": "RELEASED", "liberada_en": ahora()}})
        if reserva:
            for it in reserva["items"]:
                self.db.products.update_one({"_id": it["product_id"]}, {"$inc": {"stock": it["qty"]}})
            return pb.ReservationResponse(order_id=request.order_id, status="RELEASED")
        existente = self.db.reservations.find_one({"_id": request.order_id})
        if not existente:
            context.abort(grpc.StatusCode.NOT_FOUND, "Reserva inexistente")
        return pb.ReservationResponse(order_id=request.order_id, status=existente["status"])

    def CommitReservation(self, request, context):
        _autorizar(context, "CommitReservation")
        self.db.reservations.update_one({"_id": request.order_id, "status": "ACTIVE"},
                                        {"$set": {"status": "COMMITTED", "confirmada_en": ahora()}})
        existente = self.db.reservations.find_one({"_id": request.order_id})
        if not existente:
            context.abort(grpc.StatusCode.NOT_FOUND, "Reserva inexistente")
        if existente["status"] != "COMMITTED":
            context.abort(grpc.StatusCode.FAILED_PRECONDITION, f"Reserva en estado {existente['status']}")
        return pb.ReservationResponse(order_id=request.order_id, status="COMMITTED")


# --- Reservas a medio aplicar ---------------------------------------------------

ANTIGUEDAD_RECUPERACION_S = 60  # muy por sobre el deadline de 2 s que usa orders
INTERVALO_RECUPERACION_S = 30


def revertir_reserva(db, order_id: str, cantidades: dict[int, int]):
    """Devuelve el stock solo en los productos que aún tienen la marca de la
    reserva. Es idempotente: ejecutarla dos veces no devuelve stock dos veces."""
    for pid, qty in cantidades.items():
        db.products.update_one({"_id": pid, "reservas_aplicadas": order_id},
                               {"$inc": {"stock": qty}, "$pull": {"reservas_aplicadas": order_id}})


def quitar_marcas(db, order_id: str, cantidades: dict[int, int]):
    db.products.update_many({"_id": {"$in": list(cantidades)}}, {"$pull": {"reservas_aplicadas": order_id}})


def recuperar_reservas(db, antiguedad_s: int = ANTIGUEDAD_RECUPERACION_S) -> int:
    """Revierte reservas que quedaron PENDING (el proceso cayó entre el descuento
    y la activación) y limpia marcas sobrantes. Devuelve cuántas revirtió."""
    limite = ahora() - timedelta(seconds=antiguedad_s)
    revertidas = 0
    while True:
        # Reclamo atómico: dos instancias no pueden revertir la misma reserva.
        reserva = db.reservations.find_one_and_update(
            {"status": "PENDING", "creado_en": {"$lt": limite}}, {"$set": {"status": "FAILED"}})
        if not reserva:
            break
        cantidades = {it["product_id"]: it["qty"] for it in reserva["items"]}
        revertir_reserva(db, reserva["_id"], cantidades)
        db.reservations.delete_one({"_id": reserva["_id"], "status": "FAILED"})
        revertidas += 1
        log("inventory", "reserva_recuperada", order_id=reserva["_id"])
    # Reclamadas en una ejecución anterior que se cortó antes de terminar.
    for reserva in db.reservations.find({"status": "FAILED"}):
        revertir_reserva(db, reserva["_id"], {it["product_id"]: it["qty"] for it in reserva["items"]})
        db.reservations.delete_one({"_id": reserva["_id"], "status": "FAILED"})
        revertidas += 1
    # Marcas de reservas que sí quedaron ACTIVE/COMMITTED/RELEASED: solo se quitan.
    for prod in db.products.find({"reservas_aplicadas.0": {"$exists": True}}, {"reservas_aplicadas": 1}):
        for order_id in prod["reservas_aplicadas"]:
            estado = (db.reservations.find_one({"_id": order_id}, {"status": 1}) or {}).get("status")
            if estado in ("ACTIVE", "COMMITTED", "RELEASED"):
                db.products.update_one({"_id": prod["_id"]}, {"$pull": {"reservas_aplicadas": order_id}})
    return revertidas


def _ciclo_recuperacion(db, detener: threading.Event):
    while not detener.wait(INTERVALO_RECUPERACION_S):
        try:
            recuperar_reservas(db)
        except Exception as exc:  # noqa: BLE001 - el ciclo no debe morir
            log("inventory", "recuperacion_error", error=type(exc).__name__)


def iniciar(db, secretos) -> grpc.Server:
    credenciales = grpc.ssl_server_credentials(
        [(secretos.get("grpc_server_key").encode(), secretos.get("grpc_server_cert").encode())],
        root_certificates=secretos.get("grpc_ca_cert").encode(),
        require_client_auth=True)
    servidor = grpc.server(futures.ThreadPoolExecutor(max_workers=16),
                           options=[("grpc.max_receive_message_length", 64 * 1024),
                                    ("grpc.max_send_message_length", 256 * 1024)])
    pb_grpc.add_InventoryServiceServicer_to_server(InventoryServicer(db), servidor)
    servidor.add_secure_port(f"127.0.0.1:{PUERTOS['inventory_grpc']}", credenciales)
    recuperar_reservas(db)  # antes de aceptar llamadas: deja el stock consistente
    servidor.start()
    log("inventory", "grpc_iniciado", puerto=PUERTOS["inventory_grpc"])
    detener = threading.Event()
    threading.Thread(target=_ciclo_recuperacion, args=(db, detener), daemon=True).start()
    servidor.detener_recuperacion = detener
    return servidor
