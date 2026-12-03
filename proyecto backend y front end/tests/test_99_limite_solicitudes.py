import uuid

import httpx

from conftest import API


def test_rate_limit_login():
    # Un email distinto por intento: así responde el límite por IP del gateway y
    # no el bloqueo por email del Auth Service (que también usa 429).
    codigos = []
    with httpx.Client(timeout=10) as c:
        for _ in range(40):
            r = c.post(f"{API}/auth/login", json={"email": f"nadie-{uuid.uuid4().hex[:8]}@cliente.test",
                                                     "password": "ClaveErronea1"})
            codigos.append(r.status_code)
            if r.status_code == 429:
                assert r.headers["Retry-After"] == "60"
                break
    assert 429 in codigos
    assert set(codigos[:-1]) <= {401}
