"""Verifica, una por una, las correcciones de seguridad posteriores a la Evaluación 2.

Requiere el sistema en ejecución con un plazo de pago corto:
    python run_all.py --reset --ttl-pago 30

Uso (en otra consola, con el entorno virtual activado):
    python scripts/verificar_correcciones.py

Imprime [OK] o [FALLO] por cada punto y termina con código 0 solo si todo pasa.
Crea dos cuentas nuevas de prueba (correos @verificacion.test); no modifica las del seed.
No imprime tokens, contraseñas ni secretos.
"""
import os
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "backend"))

from common.config import PUERTOS  # noqa: E402

API = f"http://127.0.0.1:{PUERTOS['gateway']}/api/v1"
GRAPHQL_DIRECTO = f"http://127.0.0.1:{PUERTOS['graphql']}/graphql"
CLAVE = "Verifica2026"  # solo para las cuentas desechables que crea este script
resultados: list[tuple[str, bool, str]] = []


def informar(punto: str, ok: bool, detalle: str):
    resultados.append((punto, ok, detalle))
    print(f"[{'OK' if ok else 'FALLO'}] {punto}\n       {detalle}", flush=True)


def registrar_cuenta() -> str:
    email = f"verif-{uuid.uuid4().hex[:8]}@verificacion.test"
    r = httpx.post(f"{API}/auth/register", json={"nombre": "Cuenta Verificacion", "email": email, "password": CLAVE},
                   timeout=10)
    assert r.status_code == 201, f"registro falló: {r.status_code} {r.text}"
    return email


def login(email: str, clave: str) -> httpx.Response:
    return httpx.post(f"{API}/auth/login", json={"email": email, "password": clave},
                      headers={"X-Token-Delivery": "body"}, timeout=10)


# 1 ---------------------------------------------------------------------------
def punto1_graphql_sin_credencial():
    cuerpo = {"query": "{ misPedidos { total } }"}
    sin = httpx.post(GRAPHQL_DIRECTO, json=cuerpo, headers={"X-Service-Id": "gateway"}, timeout=5)
    vacia = httpx.post(GRAPHQL_DIRECTO, json=cuerpo, headers={"X-Service-Id": "gateway", "X-Service-Secret": ""},
                       timeout=5)
    falsa = httpx.post(GRAPHQL_DIRECTO, json=cuerpo,
                       headers={"X-Service-Id": "gateway", "X-Service-Secret": "inventado"}, timeout=5)
    codigos = [r.status_code for r in (sin, vacia, falsa)]
    informar("1. GraphQL rechaza llamadas directas sin la credencial del Gateway",
             codigos == [403, 403, 403],
             f"sin secreto / secreto vacío / secreto inventado -> HTTP {codigos} (se espera [403, 403, 403]). "
             "El caso 'secreto ausente en Vault' lo cubre `npm test`.")


# 2 ---------------------------------------------------------------------------
def punto2_graphql_costo_nan(token: dict):
    consulta = "query($t: Int!) { misPedidos(tamano: $t) { total } }"
    r = httpx.post(f"{API}/graphql", headers=token, json={"query": consulta, "variables": {"t": "abc"}}, timeout=10)
    codigo = (r.json().get("errors") or [{}])[0].get("extensions", {}).get("code")
    informar("2. GraphQL: un tamaño no numérico no se salta el límite de costo",
             codigo == "QUERY_TOO_COSTLY",
             f"tamano='abc' -> código {codigo} (se espera QUERY_TOO_COSTLY, no BAD_USER_INPUT).")


# 3 ---------------------------------------------------------------------------
def punto3_memoria_gateway():
    # Se carga el Gateway en este proceso solo para medir sus estructuras en memoria.
    os.environ.setdefault("VAULT_TOKEN", "solo-para-medir-memoria")
    from api_gateway import main as gw

    gw._cubetas.clear()
    for i in range(25_000):  # 25 000 IPs distintas en una ráfaga
        gw.permitir(f"10.{i // 65536}.{(i // 256) % 256}.{i % 256}", "general")
    cubetas = len(gw._cubetas)

    gw._cache_tokens.clear()
    vence = time.monotonic() + 60
    for i in range(25_000):  # 25 000 tokens distintos en caché
        gw._cache_tokens[f"t{i}"] = (vence, {"user_id": "x", "roles": []})
        gw._podar_memoria(time.monotonic())
    tokens = len(gw._cache_tokens)
    tope = gw.MAX_ENTRADAS_MEMORIA + 1
    informar("3. El Gateway no acumula memoria sin límite",
             cubetas <= tope and tokens <= tope,
             f"tras 25 000 IPs: {cubetas} cubetas; tras 25 000 tokens: {tokens} en caché (tope {tope}).")


# 4 ---------------------------------------------------------------------------
def punto4_cabeceras():
    esperadas = {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer"}
    faltan = []
    for ruta in ("/products", "/orders/me", "/no-existe"):
        r = httpx.get(f"{API}{ruta}", timeout=5)
        for k, v in esperadas.items():
            if r.headers.get(k) != v:
                faltan.append(f"{ruta}:{k}")
        if "frame-ancestors 'none'" not in r.headers.get("Content-Security-Policy", ""):
            faltan.append(f"{ruta}:Content-Security-Policy")
    informar("4. Cabeceras de seguridad en todas las respuestas (200, 401 y 404)", not faltan,
             "todas presentes" if not faltan else f"faltan: {faltan}")


# 5 ---------------------------------------------------------------------------
def punto5_bloqueo_atomico():
    email = registrar_cuenta()
    estados = []
    barrera = threading.Barrier(5)

    def intento():
        barrera.wait()  # los 5 intentos salen al mismo tiempo
        estados.append(login(email, "ClaveIncorrecta1").status_code)

    hilos = [threading.Thread(target=intento) for _ in range(5)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    correcta = login(email, CLAVE).status_code
    informar("5. Cinco intentos fallidos simultáneos bloquean la cuenta",
             sorted(estados) == [401] * 5 and correcta == 429,
             f"intentos simultáneos -> {sorted(estados)}; luego con la clave correcta -> HTTP {correcta} "
             "(se espera 429: cuenta bloqueada 5 minutos).")


# 6 ---------------------------------------------------------------------------
def punto6_colision_id():
    fuente = (RAIZ / "backend" / "orders_service" / "main.py").read_text(encoding="utf-8")
    ok = ("Colisión del identificador aleatorio" in fuente
          and 'raise HTTPException(409, "No fue posible registrar el pedido' in fuente)
    informar("6. Orders: colisión de ID de pedido responde 409 en vez de 500", ok,
             "no se puede provocar desde fuera (1 en 4 300 millones); se verifica que el manejo esté en el código. "
             "La idempotencia normal la prueba test_idempotency_key_evita_pedidos_duplicados.")


# 7 ---------------------------------------------------------------------------
def punto7_pago_pedido_vencido(token: dict):
    r = httpx.post(f"{API}/orders", headers=token, timeout=10,
                   json={"items": [{"product_id": 4, "option_id": "normal", "qty": 1}], "tipo_entrega": "RETIRO"})
    if r.status_code != 201:
        informar("7. No se puede pagar un pedido vencido", False, f"no se pudo crear el pedido: {r.status_code} {r.text}")
        return
    pedido = r.json()
    expira = datetime.fromisoformat(pedido["expira_en"])
    espera = (expira - datetime.now(timezone.utc)).total_seconds() + 0.5
    if espera > 120:
        informar("7. No se puede pagar un pedido vencido", False,
                 "el plazo de pago es muy largo: inicia el sistema con --ttl-pago 30")
        return
    print(f"       (esperando {espera:.0f} s a que venza el pedido {pedido['id']}...)", flush=True)
    time.sleep(max(espera, 0))
    pago = httpx.post(f"{API}/payments", headers=token, json={"order_id": pedido["id"]}, timeout=10)
    mensaje = pago.json().get("error", {}).get("mensaje", "")
    if "plazo" in mensaje:
        detalle = "rechazado por la corrección nueva (pedido vencido aún sin anular)"
    elif "ANULADO" in mensaje:
        detalle = "la mantención alcanzó a anularlo antes (también correcto); repite para ver el caso nuevo"
    else:
        detalle = "respuesta inesperada"
    informar("7. No se puede pagar un pedido vencido", pago.status_code == 409 and detalle != "respuesta inesperada",
             f"HTTP {pago.status_code}, '{mensaje}' -> {detalle}.")


def main():
    try:
        httpx.get(f"http://127.0.0.1:{PUERTOS['gateway']}/health", timeout=2).raise_for_status()
    except Exception:  # noqa: BLE001
        sys.exit("El sistema no está en ejecución. Inicia: python run_all.py --reset --ttl-pago 30")

    respuesta = login(registrar_cuenta(), CLAVE)
    token = {"Authorization": f"Bearer {respuesta.json()['access_token']}"}

    punto1_graphql_sin_credencial()
    punto2_graphql_costo_nan(token)
    punto3_memoria_gateway()
    punto4_cabeceras()
    punto5_bloqueo_atomico()
    punto6_colision_id()
    punto7_pago_pedido_vencido(token)

    aprobados = sum(ok for _, ok, _ in resultados)
    print(f"\nResultado: {aprobados} de {len(resultados)} comprobaciones correctas.")
    sys.exit(0 if aprobados == len(resultados) else 1)


if __name__ == "__main__":
    main()
