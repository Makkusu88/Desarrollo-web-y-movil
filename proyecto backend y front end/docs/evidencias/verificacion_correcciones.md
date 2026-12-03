# Verificación de las correcciones de seguridad (posteriores a la Evaluación 2)

Esta guía permite comprobar, uno por uno, los 7 cambios aplicados tras la
retroalimentación, más el README. Hay dos formas:

* **Opción A — automática (≈ 1 minuto):** un script ejecuta las 7 comprobaciones y dice OK o FALLO.
* **Opción B — manual:** comandos de PowerShell para ver cada resultado con tus propios ojos.

Todos los comandos se ejecutan desde la carpeta `proyecto backend y front end`.

---

## 0. Preparación (obligatoria para A y B)

`--reset` **borra la base de datos** y la vuelve a cargar con los datos de prueba. Para no
perder los pedidos de tu demo, usa una carpeta de ejecución aparte. **Define esta variable
en las dos consolas** que vas a usar:

```powershell
$env:MRSANDWICH_RUNTIME = "$HOME\.mrsandwich\runtime-verificacion"
```

**Consola 1** — inicia el sistema con un plazo de pago corto (30 s, necesario para el punto 7):

```powershell
& $HOME\.mrsandwich\venv\Scripts\Activate.ps1
python run_all.py --reset --ttl-pago 30
```

Espera el mensaje `Sistema listo.` y deja esa consola abierta.

**Consola 2** — activa el entorno (con la misma variable `MRSANDWICH_RUNTIME` definida):

```powershell
& $HOME\.mrsandwich\venv\Scripts\Activate.ps1
```

Al terminar, detén todo con `Ctrl+C` en la consola 1.

---

## Opción A — Verificación automática

En la consola 2:

```powershell
python scripts\verificar_correcciones.py
```

Resultado esperado (el detalle puede variar levemente):

```
[OK] 1. GraphQL rechaza llamadas directas sin la credencial del Gateway
[OK] 2. GraphQL: un tamaño no numérico no se salta el límite de costo
[OK] 3. El Gateway no acumula memoria sin límite
[OK] 4. Cabeceras de seguridad en todas las respuestas (200, 401 y 404)
[OK] 5. Cinco intentos fallidos simultáneos bloquean la cuenta
[OK] 6. Orders: colisión de ID de pedido responde 409 en vez de 500
[OK] 7. No se puede pagar un pedido vencido

Resultado: 7 de 7 comprobaciones correctas.
```

Además, ejecuta las suites completas:

```powershell
python -m pytest
```

```powershell
cd backend\graphql_gateway; npm test; cd ..\..
```

Esperado: `55 passed` en pytest y `pass 7` en npm.

> El script crea cuentas desechables `verif-xxxx@verificacion.test`. Si lo ejecutas más de
> dos veces en el mismo minuto, el rate limit de login (20 por minuto) responderá 429: espera
> un minuto y vuelve a intentarlo. Eso también es la protección funcionando.

---

## Opción B — Verificación manual

### Preparación en la consola 2

Pega este bloque una sola vez. Define una función para llamar a la API mostrando el código
HTTP y lee la contraseña de Ana desde los datos de prueba (no queda escrita en esta guía):

```powershell
function Invoke-Api($Metodo, $Url, $Cuerpo = $null, $Cabeceras = @{}) {
  $json = if ($null -ne $Cuerpo) { $Cuerpo | ConvertTo-Json -Depth 5 -Compress } else { $null }
  try {
    $r = Invoke-WebRequest -Uri $Url -Method $Metodo -Headers $Cabeceras -ContentType 'application/json' -Body $json -UseBasicParsing
    Write-Output "HTTP $($r.StatusCode)"; Write-Output $r.Content
  } catch {
    Write-Output "HTTP $([int]$_.Exception.Response.StatusCode)"
    Write-Output $_.ErrorDetails.Message
  }
}
$API = 'http://localhost:8000/api/v1'
$ana = (Get-Content scripts\seed_data.json -Raw -Encoding UTF8 | ConvertFrom-Json).usuarios | Where-Object email -eq 'ana@cliente.test'
$login = Invoke-RestMethod "$API/auth/login" -Method Post -ContentType 'application/json' -Headers @{'X-Token-Delivery'='body'} -Body (@{email=$ana.email; password=$ana.password} | ConvertTo-Json)
$tokenAna = @{Authorization = "Bearer $($login.access_token)"}
```

---

### Punto 1 — GraphQL no acepta llamadas sin la credencial del Gateway

**Qué se corrigió:** el GraphQL Gateway compara la credencial recibida con la de Vault. Si
el secreto faltaba en Vault, comparar "vacío con vacío" daba *iguales* y cualquiera entraba.
Ahora un secreto vacío o ausente nunca autoriza.

**Prueba:** llamar directo al puerto interno 4000 haciéndose pasar por el Gateway, sin secreto:

```powershell
Invoke-Api POST http://127.0.0.1:4000/graphql @{query='{ misPedidos { total } }'} @{'X-Service-Id'='gateway'; 'X-Service-Secret'=''}
```

**Esperado:** `HTTP 403` con `Componente no autorizado`.

El caso exacto del fallo (secreto ausente en Vault) se prueba sin levantar nada:

```powershell
cd backend\graphql_gateway; npm test; cd ..\..
```

**Esperado:** `✔ un secreto esperado vacío o ausente nunca autoriza al llamador`.

Código: `backend/graphql_gateway/src/seguridad.js`, función `igualSeguro`.

---

### Punto 2 — Un tamaño no numérico no se salta el límite de costo de GraphQL

**Qué se corrigió:** el límite de costo multiplica por el tamaño de página. Si llegaba texto
(`"abc"`), el cálculo daba `NaN`, y `NaN > 600` es falso, así que la consulta pasaba sin
control. Ahora un valor no numérico se trata como el peor caso.

**Prueba:**

```powershell
Invoke-Api POST "$API/graphql" @{query='query($t: Int!) { misPedidos(tamano: $t) { total } }'; variables=@{t='abc'}} $tokenAna
```

**Esperado:** un error con `"code":"QUERY_TOO_COSTLY"`. Antes de la corrección el código era
`BAD_USER_INPUT`, que llega más tarde, ya pasado el control de costo.

Comparación con una consulta normal, que debe funcionar:

```powershell
Invoke-Api POST "$API/graphql" @{query='{ misPedidos(tamano: 5) { total } }'} $tokenAna
```

**Esperado:** `HTTP 200` con `{"data":{"misPedidos":{"total":...}}}`.

Código: `backend/graphql_gateway/src/limites.js`, función `argumentoEntero`.

---

### Punto 3 — El API Gateway no acumula memoria sin límite

**Qué se corrigió:** el Gateway guarda en memoria un contador de rate limit por IP y una caché
de tokens. Ninguno tenía tope: un atacante que rotara IPs o enviara miles de tokens falsos
podía llenar la RAM hasta tumbar el Gateway. Ahora ambos se limpian solos al superar 10 000
entradas.

**Prueba:** no se puede reproducir a mano (requiere miles de IPs distintas). Se comprueba con
el punto 3 del script automático (Opción A), que simula 25 000 IPs y 25 000 tokens dentro del
propio Gateway.

**Esperado:** `[OK] 3. ...` con ambos números menores o iguales a 10 001.

Código: `backend/api_gateway/main.py`, función `_podar_memoria`.

---

### Punto 4 — Cabeceras de seguridad en todas las respuestas

**Qué se corrigió:** la API ahora indica al navegador que no interprete sus respuestas como
página, que no se pueda incrustar en un `iframe` (clickjacking) y que no filtre la URL de origen.

**Prueba en consola:**

```powershell
curl.exe -s -D - -o NUL http://localhost:8000/api/v1/products
```

```powershell
curl.exe -s -D - -o NUL http://localhost:8000/api/v1/orders/me
```

**Esperado en ambas** (la segunda es un 401: las cabeceras también van en los errores):

```
X-Content-Type-Options: nosniff
Cache-Control: no-store
Content-Security-Policy: default-src 'none'; frame-ancestors 'none'
X-Frame-Options: DENY
Referrer-Policy: no-referrer
```

**Prueba en el navegador:** abre <http://localhost:8080>, presiona `F12` → pestaña **Red
(Network)** → recarga → haz clic en la petición `products` → **Encabezados de respuesta**.

Código: `backend/api_gateway/main.py`, función `con_cabeceras_seguras`.

---

### Punto 5 — Los intentos fallidos simultáneos sí bloquean la cuenta

**Qué se corrigió:** tras 5 intentos fallidos la cuenta se bloquea 5 minutos. El contador se
leía y se escribía en dos pasos: si llegaban 5 intentos al mismo tiempo, todos leían "0" y
escribían "1", y el bloqueo no se activaba nunca. Ahora el incremento es atómico (`$inc` de
MongoDB).

**Prueba manual del bloqueo** (crea una cuenta desechable para no bloquear a Ana):

```powershell
$correo = "manual-$(Get-Random)@verificacion.test"
Invoke-Api POST "$API/auth/register" @{nombre='Prueba Manual'; email=$correo; password='Verifica2026'}
1..5 | ForEach-Object { Invoke-Api POST "$API/auth/login" @{email=$correo; password='ClaveIncorrecta1'} | Select-Object -First 1 }
Invoke-Api POST "$API/auth/login" @{email=$correo; password='Verifica2026'}
```

**Esperado:** registro `HTTP 201`, cinco `HTTP 401` y el último login, **con la contraseña
correcta**, `HTTP 429` con `Demasiados intentos fallidos. Espera unos minutos e intenta de nuevo`.

El bloqueo se aplica por email, exista o no la cuenta: un email que nadie registró
también recibe `HTTP 429` al sexto intento, así la respuesta no revela qué cuentas existen.

La parte *simultánea* (los 5 intentos en el mismo instante, que es lo que fallaba antes)
la prueba el punto 5 del script automático, que lanza los 5 intentos en paralelo.

Código: `backend/auth_service/main.py`, función `login`.

---

### Punto 6 — Choque de ID de pedido: responde 409 en lugar de 500

**Qué se corrigió:** cada pedido recibe un ID aleatorio (`PED-XXXXXXXX`). Si por azar se
repetía un ID existente y el cliente no enviaba `Idempotency-Key`, el servicio se caía con
error 500. Ahora libera el stock reservado y responde 409 para que el cliente reintente.

**Prueba:** no se puede provocar desde fuera (la probabilidad es 1 en ~4 300 millones). Se
verifica revisando el código: `backend/orders_service/main.py`, función `crear_pedido`,
bloque `except DuplicateKeyError`.

El comportamiento normal de idempotencia (mismo `Idempotency-Key` → mismo pedido) sigue
funcionando y lo comprueba `test_idempotency_key_evita_pedidos_duplicados` en pytest.

---

### Punto 7 — No se puede iniciar el pago de un pedido vencido

**Qué se corrigió:** un pedido impago vence al cumplirse el plazo, pero la tarea que lo anula
corre cada 10 segundos. En esos segundos se podía iniciar un pago que luego terminaba en
reembolso. Ahora Payments revisa el vencimiento antes de cobrar.

**Prueba** (el sistema debe estar iniciado con `--ttl-pago 30`):

```powershell
$pedido = Invoke-RestMethod "$API/orders" -Method Post -ContentType 'application/json' -Headers $tokenAna -Body (@{items=@(@{product_id=4; option_id='normal'; qty=1}); tipo_entrega='RETIRO'} | ConvertTo-Json -Depth 5)
"Pedido $($pedido.id) vence en: $($pedido.expira_en)"
Start-Sleep -Seconds 31
Invoke-Api POST "$API/payments" @{order_id=$pedido.id} $tokenAna
```

**Esperado:** `HTTP 409` con uno de estos mensajes:

* `El plazo para pagar este pedido venció` → lo rechazó **la corrección nueva** (caso que antes se cobraba).
* `El pedido está ANULADO y no admite un nuevo pago` → la tarea de mantención alcanzó a anularlo antes. También es correcto; repite el bloque para ver el primer mensaje.

Comparación: un pedido **dentro** del plazo sí permite pagar.

```powershell
$pedido2 = Invoke-RestMethod "$API/orders" -Method Post -ContentType 'application/json' -Headers $tokenAna -Body (@{items=@(@{product_id=4; option_id='normal'; qty=1}); tipo_entrega='RETIRO'} | ConvertTo-Json -Depth 5)
Invoke-Api POST "$API/payments" @{order_id=$pedido2.id} $tokenAna
```

**Esperado:** `HTTP 201` con un `checkout_url`.

> Ana puede tener como máximo 3 pedidos pendientes de pago. Si recibes
> `Tienes demasiados pedidos pendientes de pago`, espera 30 s a que venzan o reinicia con `--reset`.

Código: `backend/payments_service/main.py`, función `iniciar_pago`.

---

### Punto 8 — README reproducible

**Qué se agregó:** [`README.md`](../../README.md) con requisitos, instalación, arranque,
pruebas y la checklist de 14 puntos de la defensa técnica, cada uno con su código y su prueba.

**Prueba:** que otra persona del equipo, en otro PC, siga **solo** el README desde la sección 2
hasta la 5 y obtenga `Sistema listo.` y `55 passed`.
