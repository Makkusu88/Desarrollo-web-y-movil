# Mr. Sandwich — Backend seguro de microservicios

Sistema de pedidos en línea de Mr. Sandwich: catálogo, cuenta de cliente, carrito,
pedidos con retiro o delivery, pago mediante una pasarela simulada, panel de cocina
y panel de administración.

Este documento contiene **todo lo necesario para instalar, iniciar y probar el
proyecto desde cero**. No hace falta ninguna otra instrucción.

---

## 1. Arquitectura

Cada microservicio es un **proceso independiente**, con su propio puerto, su propia
base de datos y su propio usuario de MongoDB. No existe una aplicación única que
registre todos los routers: cada servicio se lanza por separado con `uvicorn`.

| Componente | Tecnología | Puerto (solo 127.0.0.1) | Base de datos | Responsabilidad |
|---|---|---|---|---|
| API Gateway | FastAPI | 8000 | — | Única puerta de entrada pública: autenticación, roles, rate limit, anti-CSRF, enrutamiento |
| Auth Service | FastAPI | 8101 | `ms_auth` | Credenciales (hash scrypt), sesiones, bloqueo por intentos, recuperación de contraseña |
| Clients Service | FastAPI | 8102 | `ms_clients` | Perfil y direcciones del cliente |
| Inventory Service | FastAPI + gRPC | 8103 / 50051 | `ms_inventory` | Catálogo, precios oficiales, reservas atómicas de stock |
| Orders Service | FastAPI | 8104 | `ms_orders` | Pedidos, estados, expiración de impagos |
| Payments Service | FastAPI | 8105 | `ms_payments` | Pagos, webhook firmado del proveedor |
| Analytics Service | FastAPI | 8106 | `ms_analytics` | Reportes de ventas (ETL seudonimizado desde Orders) |
| GraphQL Gateway | Node.js + Apollo | 4000 | — | Consultas que agregan Orders + Inventory + Payments + Analytics |
| Proveedor de pagos | FastAPI | 8300 | — | Pasarela simulada (entorno académico) |
| Frontend | HTML/JS estático | 8080 | — | Interfaz web |
| HashiCorp Vault | Vault (modo dev) | 8200 | — | Gestor de secretos |
| MongoDB | MongoDB 8 (`--auth`) | 27018 | — | Persistencia en disco |

Diagramas C4, UML y de secuencia: [`docs/diagramas/`](docs/diagramas/) y [`docs/figuras/`](docs/figuras/).

### Cómo se protege la comunicación

```
Navegador ──HTTPS/cookie HttpOnly──► API Gateway ──secreto por par (Vault) + identidad firmada Ed25519──► microservicio
                                         │                                                                   │
                                         └──► Auth Service (/introspect)                    Orders ──gRPC mTLS──► Inventory
```

* **El navegador nunca habla con un microservicio.** Todos escuchan solo en `127.0.0.1`
  y rechazan (403) cualquier llamada sin la credencial servicio-a-servicio correcta.
* **Credenciales diferenciadas:** cada par llamador→destino tiene su propio secreto,
  generado aleatoriamente en cada arranque y entregado por Vault. Cada servicio recibe
  un token de Vault que solo puede leer *sus* secretos.
* **Identidad del usuario:** el Gateway valida la sesión contra Auth Service y reenvía
  la identidad (`user_id`, roles) **firmada con Ed25519** y con vencimiento de 60 s.
  Los servicios verifican la firma con la clave pública; las cabeceras de identidad
  enviadas por el navegador se descartan.
* **gRPC Orders→Inventory** usa TLS mutuo con una CA interna; Inventory autoriza cada
  método según el CN del certificado del cliente.

---

## 2. Requisitos previos

| Herramienta | Versión probada | Verificar con |
|---|---|---|
| Python | 3.11 o superior (probado con 3.13) | `python --version` |
| Node.js | 20 o superior (probado con 24) | `node --version` |
| MongoDB Community Server | 8.0 | `mongod --version` |
| HashiCorp Vault | 1.15 o superior (probado con 2.1) | `vault version` |

`vault` debe estar en el `PATH`. Si `mongod` no está en el `PATH`, `run_all.py` lo busca en
`C:\Program Files\MongoDB\Server\*\bin\mongod.exe`; también se puede indicar con la variable
de entorno `MONGOD_PATH`.

**No se necesita ninguna contraseña ni clave manual:** todas las credenciales (usuarios
de MongoDB, secretos entre servicios, claves de firma, certificados gRPC, claves del
proveedor de pagos) se generan aleatoriamente en cada arranque y se guardan en Vault.

---

## 3. Instalación (una sola vez)

Desde la carpeta `proyecto backend y front end`:

```powershell
# 1. Entorno virtual de Python (fuera de OneDrive para que no se sincronice)
python -m venv $HOME\.mrsandwich\venv
& $HOME\.mrsandwich\venv\Scripts\Activate.ps1

# 2. Dependencias de Python (servicios + pruebas)
pip install -r requirements-dev.txt

# 3. Dependencias del GraphQL Gateway (versiones fijadas en package-lock.json)
cd backend\graphql_gateway
npm ci
cd ..\..
```

---

## 4. Iniciar el sistema

Con el entorno virtual activado:

```powershell
python run_all.py --reset
```

El script, en orden: inicia MongoDB con autenticación, inicia Vault, genera y publica
todos los secretos, crea un usuario de MongoDB por servicio, carga los datos de prueba
(`--reset` reinicia las bases), levanta los 7 servicios Python, el GraphQL Gateway, el
API Gateway y el frontend. Al terminar muestra `Sistema listo.`

* Frontend: <http://localhost:8080>
* API: `http://localhost:8000/api/v1/...`
* Logs JSON por servicio: `~/.mrsandwich/runtime/logs/`

Detener: `Ctrl+C` en la misma consola, o desde otra consola `python run_all.py stop`.

Opciones:

| Opción | Uso |
|---|---|
| `--reset` | Reinicia las bases con los datos de `scripts/seed_data.json` |
| `--ttl-pago 30` | Segundos para pagar un pedido antes de que expire (por defecto 600) |
| `--perfil carga` | Desactiva el rate limit para pruebas de carga |

### Usuarios de prueba

Definidos en [`scripts/seed_data.json`](scripts/seed_data.json) (correo y contraseña ficticios):

| Usuario | Rol | Puede |
|---|---|---|
| `admin@mrsandwich.test` | admin | Todo: catálogo, stock, anular pedidos pagados, panel de ventas |
| `cocina@mrsandwich.test` | staff | Ver pedidos del local, cambiar estados, ajustar stock |
| `ana@cliente.test` | cliente | Comprar y ver sus propios pedidos |
| `pedro@cliente.test` | cliente | Comprar y ver sus propios pedidos |

---

## 5. Ejecutar las pruebas

Las pruebas de integración usan el sistema real en ejecución. En una consola:

```powershell
python run_all.py --reset --ttl-pago 30
```

En otra consola (con el entorno virtual activado):

```powershell
# Suite completa de integración (incluye la caída del gestor de secretos, ~2 min más)
python -m pytest

# Pruebas unitarias del GraphQL Gateway (límites de costo/profundidad y autenticación del llamador)
cd backend\graphql_gateway
npm test
```

`--ttl-pago 30` es necesario para la prueba de expiración de pedidos impagos.
`--reset` deja el stock inicial que esperan las pruebas.

### Qué verifica cada archivo

| Archivo | Contenido |
|---|---|
| `tests/test_01_contratos.py` | Contratos REST: catálogo, registro, política de contraseña, recuperación, direcciones, cotización en servidor |
| `tests/test_02_seguridad.py` | Sin sesión, logout, roles, CSRF, pedidos/direcciones ajenos, acceso directo a servicios internos, identidad falsificada, precio manipulado, webhook falsificado, logs sin secretos, cabeceras de seguridad |
| `tests/test_03_negocio.py` | Flujo completo de compra, pago duplicado, stock insuficiente, reserva atómica, anulación y expiración que devuelven stock, idempotencia, transiciones de estado, analítica |
| `tests/test_04_graphql_grpc_resiliencia.py` | Agregación GraphQL de 3+ servicios, límites de costo, gRPC mTLS y autorización por método, caída de Inventory, Payments, Analytics, proveedor y Vault |
| `tests/test_05_riesgos_concurrencia.py` | Cupo de pedidos pendientes con pedidos simultáneos, bloqueo de login también para emails inexistentes (sin enumerar cuentas), recuperación de reservas gRPC a medio aplicar |
| `tests/test_99_limite_solicitudes.py` | Rate limit del login |
| `backend/graphql_gateway/test/limites.test.js` | Profundidad y costo de consultas, comparación segura de secretos |

Verificación de las correcciones posteriores a la Evaluación 2 (7 comprobaciones, OK/FALLO):
`python scripts/verificar_correcciones.py`. La guía paso a paso, con comandos manuales, está en
[`docs/evidencias/verificacion_correcciones.md`](docs/evidencias/verificacion_correcciones.md).

Scripts de evidencia (leen MongoDB directamente, sin mostrar credenciales):
`python scripts/ver_pedido.py PED-XXXXXXXX` y `python scripts/ver_producto.py <id>`.

---

## 6. Checklist de la defensa técnica

Relación entre cada punto de la checklist de la retroalimentación y dónde se cumple.

| # | Comprobación | Implementación | Prueba que lo demuestra |
|---|---|---|---|
| 1 | Se inicia siguiendo solo las instrucciones entregadas | Este README + `run_all.py` | Secciones 3 y 4 |
| 2 | Inventory, Orders, Clients y Payments se ejecutan independientemente | Un proceso `uvicorn` por servicio (`run_all.py`, `SERVICIOS_PY`) | `test_caso5_acceso_directo_a_servicios_privados`, pruebas de caída en `test_04` |
| 3 | Los datos se conservan después de reiniciar | MongoDB en disco (`mongo-data`); sin `--reset` los datos se mantienen | `scripts/ver_pedido.py` antes y después de reiniciar |
| 4 | Contraseñas con hash adaptativo | scrypt con sal aleatoria (`backend/common/passwords.py`) | `test_S03_registro_y_perfil`, `test_S06_S07_recuperacion_de_contrasena` |
| 5 | El API Gateway rechaza solicitudes sin autenticación | `api_gateway/main.py` + tabla de rutas `routes.py` | `test_caso2_sin_sesion`, `test_caso2_logout_revoca_token` |
| 6 | Distingue clientes y administradores | Roles por ruta en el Gateway y otra vez en cada servicio (`requiere_identidad`) | `test_caso3_rol_sin_permiso` |
| 7 | Un usuario no puede ver ni modificar pedidos ajenos | `puede_ver()` en Orders (responde 404), filtro por `user_id` en Payments y Clients | `test_caso4_pedido_ajeno`, `test_caso4_direccion_de_otro_cliente` |
| 8 | Precios y montos se calculan en el servidor | Cotización gRPC en Inventory; el precio del navegador se descarta (`extra="ignore"`) | `test_caso6_precio_alterado_se_ignora`, `test_S15_cotizacion_calcula_en_servidor` |
| 9 | El inventario controla reservas y evita stock negativo | `ReserveStock` con descuento condicional `stock >= qty` y reversión | `test_stock_insuficiente_no_crea_pedido`, `test_reserva_atomica_entre_productos` |
| 10 | El pago requiere confirmación autorizada | Webhook con firma HMAC + verificación de estado y monto con el proveedor | `test_caso6_cliente_no_puede_marcar_pagado`, `test_caso6_webhook_falsificado` |
| 11 | GraphQL agrega servicios independientes | `resumenPedido` (Orders+Inventory+Payments) y `panelAdmin` (Analytics+Inventory) | `test_agregacion_combina_tres_subsistemas` |
| 12 | Los secretos no están en el código | Todo se genera en `scripts/bootstrap.py` y se lee de Vault (`common/secret_provider.py`) | `test_logs_sin_secretos_ni_credenciales`, `test_gestor_de_secretos_no_responde_usa_cache` |
| 13 | Las pruebas tienen aserciones y resultados verificables | Sección 5 | Salida de `pytest` y `npm test` |
| 14 | Decisiones y limitaciones explicadas | Sección 7 | — |

### Respuesta a los hallazgos de la Evaluación 2

| Hallazgo | Estado actual |
|---|---|
| Todos los routers se registraban con `include_router()` en una sola app | Cada servicio es un proceso aparte con su propia base y credenciales |
| Orders aceptaba el total enviado por el consumidor | El total se recalcula siempre desde Inventory; los precios enviados se ignoran |
| Payments aprobaba directamente los montos recibidos | El pago solo se aprueba con webhook firmado y tras consultar estado y monto al proveedor |
| GraphQL consultaba pedidos sin verificar propiedad | GraphQL reenvía la identidad firmada; Orders aplica la regla de propiedad |
| Clave JWT en el código, sin gestor de secretos | Sesiones opacas en Auth Service; claves y secretos generados al arrancar y entregados por Vault |
| Login 500, pedido 401, pago 500, error de identificador GraphQL | Flujo completo verificado por `test_flujo_completo_delivery` |

---

## 7. Decisiones y limitaciones

* **Vault en modo desarrollo** (en memoria): los secretos se regeneran en cada arranque.
  En producción se usaría Vault con almacenamiento persistente y *unseal*.
* **Una instancia de MongoDB con una base y un usuario por servicio:** ningún servicio
  puede leer la base de otro (rol `readWrite` solo sobre su base). En producción cada base
  podría estar en un clúster distinto.
* **Proveedor de pagos simulado:** reproduce el patrón real (sesión de checkout, webhook
  firmado, consulta de verificación); no se procesan tarjetas reales.
* **Sesiones opacas en lugar de JWT:** permiten revocar al instante (logout, cambio de
  contraseña). El Gateway guarda en caché la validación hasta 15 s, así que una sesión
  revocada desde otro dispositivo puede seguir válida ese tiempo como máximo.
* **Rate limit en memoria del Gateway:** suficiente con una sola instancia; con varias
  instancias se usaría un almacén compartido (p. ej. Redis).
* **HTTP local sin TLS** entre navegador y Gateway: la cookie se marca `Secure`
  automáticamente cuando el Gateway se sirve por HTTPS.
