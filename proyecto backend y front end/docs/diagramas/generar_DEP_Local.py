"""Genera el diagrama de despliegue local de Mr. Sandwich como SVG (estilo C4).

Uso: python generar_DEP_Local.py DEP_Local.svg
Para la figura del informe, abrir el SVG en Edge o Chrome y capturarlo en PNG con escala 2.

Orden de lectura, de izquierda a derecha: navegador, API Gateway (único punto público),
procesos privados (Auth y GraphQL, y luego los subsistemas de negocio) y, a la derecha,
MongoDB. Abajo quedan Vault y los dobles de prueba.
"""
import sys
from html import escape

W, H = 2330, 1330
AZUL = "#438DD5"
AZUL_OSC = "#1168BD"
GRIS = "#8C8C8C"
LINEA = "#555555"
out = []
finales = []  # textos oscuros: se dibujan al final, encima de las líneas


def t(x, y, s, size=13, color="#000", weight="normal", anchor="middle", italic=False):
    st = "italic" if italic else "normal"
    halo = ' stroke="#fff" stroke-width="5" stroke-linejoin="round" paint-order="stroke"' if color != "#fff" else ""
    (finales if halo else out).append(
        f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" font-weight="{weight}" '
        f'text-anchor="{anchor}" font-style="{st}"{halo}>{escape(s)}</text>')


def lines(x, y, textos, size=13, color="#000", weight="normal", anchor="middle", italic=False):
    for i, s in enumerate(textos):
        t(x, y + i * (size + 3), s, size, color, weight, anchor, italic)


def nodo(x, y, w, h, titulo, tech, dash=False):
    d = ' stroke-dasharray="8 5"' if dash else ""
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="none" stroke="#888" stroke-width="1.5"{d}/>')
    t(x + 12, y + 24, titulo, 16, weight="bold", anchor="start")
    t(x + 12, y + 42, tech, 12, "#444", anchor="start")


def caja(x, y, w, h, titulo, tech, desc, color=AZUL):
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="5" fill="{color}" stroke="#2E6295"/>')
    cx = x + w / 2
    t(cx, y + 24, titulo, 16, "#fff", "bold")
    t(cx, y + 41, tech, 12, "#fff", italic=True)
    lines(cx, y + 62, desc, 12, "#fff")


def cilindro(x, y, w, h, titulo, desc):
    ry = 9
    out.append(f'<path d="M{x},{y+ry} A{w/2},{ry} 0 0 1 {x+w},{y+ry} L{x+w},{y+h-ry} '
               f'A{w/2},{ry} 0 0 1 {x},{y+h-ry} Z" fill="{AZUL}" stroke="#2E6295"/>')
    out.append(f'<path d="M{x},{y+ry} A{w/2},{ry} 0 0 0 {x+w},{y+ry}" fill="none" stroke="#2E6295"/>')
    t(x + w / 2, y + 36, titulo, 14, "#fff", "bold")
    t(x + w / 2, y + 53, desc, 11, "#fff")


def flecha(puntos, etiqueta=None, pos=None, tech=None, anchor="middle", punta=True):
    d = "M" + " L".join(f"{x},{y}" for x, y in puntos)
    out.append(f'<path d="{d}" fill="none" stroke="#fff" stroke-width="7"/>')
    m = ' marker-end="url(#punta)"' if punta else ""
    out.append(f'<path d="{d}" fill="none" stroke="{LINEA}" stroke-width="1.6"{m}/>')
    if etiqueta:
        x, y = pos
        textos = etiqueta if isinstance(etiqueta, (list, tuple)) else [etiqueta]
        lines(x, y, textos, 12, "#222", "bold", anchor)
        if tech:
            t(x, y + 15 * len(textos), tech, 11, "#555", anchor=anchor, italic=True)


out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'font-family="Arial, Helvetica, sans-serif">')
out.append('<defs><marker id="punta" markerWidth="10" markerHeight="8" refX="9" refY="4" orient="auto">'
           f'<path d="M0,0 L10,4 L0,8 Z" fill="{LINEA}"/></marker></defs>')
out.append(f'<rect width="{W}" height="{H}" fill="#fff"/>')
t(W / 2, 34, "Despliegue - Desarrollo local", 26, "#333", "bold")
t(W / 2, 60, "Ejecución local con run_all.py. Todos los procesos escuchan solo en 127.0.0.1", 15, "#555")

# ------------------------------------------------------------------ Nodos
nodo(20, 78, 2290, 1232, "Equipo de desarrollo", "[Windows 11, Python 3.12, Node.js 26]")

# Columna 1: navegador y servidor estático
nodo(40, 470, 300, 220, "Navegador local", "[Google Chrome 158]")
caja(60, 525, 260, 140, "Frontend responsivo", "[HTML, CSS y JavaScript]",
     ["Interfaz para visitantes,", "clientes, staff y", "administradores."])
nodo(40, 790, 300, 190, "Servidor de archivos estáticos", "[python -m http.server, 127.0.0.1:8080]")
caja(60, 850, 260, 110, "Archivos del frontend", "[carpeta frontend/]", ["HTML, CSS, JavaScript", "e imágenes."])

# Columna 2: proceso de entrada
nodo(400, 470, 300, 220, "Proceso de entrada", "[uvicorn, 127.0.0.1:8000]")
caja(420, 525, 260, 140, "API Gateway", "[Python, FastAPI]",
     ["Único punto público. Valida la", "sesión, roles, anti-CSRF y límites", "de uso, y firma la identidad."])

# Columna 3: procesos privados
nodo(790, 250, 1090, 770, "Procesos privados", "[uvicorn y Node.js, solo aceptan credencial de servicio e identidad firmada]")
caja(860, 310, 260, 110, "Auth Service", "[Python, FastAPI, :8101]", ["Registra, autentica y emite", "y valida sesiones."])
caja(860, 700, 260, 110, "GraphQL Gateway", "[Node.js, Apollo Server, :4000]",
     ["Agrega datos de varios subsistemas", "con límites de profundidad y costo."])

nodo(1210, 450, 640, 540, "Subsistemas de negocio", "[uno por proceso, cada uno con su propia base]", dash=True)
CB, CC = 1240, 1600
caja(CB, 510, 250, 100, "clients", "[Python, FastAPI, :8102]", ["Perfiles y direcciones."])
caja(CB, 670, 250, 100, "orders", "[Python, FastAPI, :8104]", ["Cotiza, crea y controla", "los pedidos."])
caja(CB, 830, 250, 100, "inventory", "[FastAPI :8103 y gRPC :50051]", ["Catálogo, stock y reservas."])
caja(CC, 670, 230, 100, "analytics", "[Python, FastAPI, :8106]", ["Copia seudonimizada de", "pedidos y reportes."])
caja(CC, 830, 230, 100, "payments", "[Python, FastAPI, :8105]", ["Inicia pagos y los confirma", "con el webhook firmado."])

# Columna 4: MongoDB
nodo(1960, 250, 330, 720, "MongoDB 9.0.4", "[127.0.0.1:27018, una base y un usuario por servicio]")
MX, MW = 1995, 265
cilindro(MX, 305, MW, 70, "ms_auth", "Credenciales y sesiones")
bases = [("ms_clients", 470, "Perfiles y direcciones"), ("ms_orders", 555, "Pedidos e historial"),
         ("ms_inventory", 640, "Productos, stock y reservas"), ("ms_analytics", 725, "Hechos de venta"),
         ("ms_payments", 810, "Pagos y eventos del webhook")]
for nombre, y, desc in bases:
    cilindro(MX, y, MW, 70, nombre, desc)

# Fila inferior: Vault y dobles de prueba
nodo(860, 1060, 440, 195, "HashiCorp Vault 2.2.1", "[modo desarrollo, 127.0.0.1:8200]")
caja(880, 1112, 400, 128, "Gestor de secretos", "[Vault KV]",
     ["Credenciales de MongoDB, secretos entre servicios,", "claves Ed25519, certificados mTLS y datos del",
      "proveedor. Un token por proceso, que solo lee", "sus propios secretos."], AZUL_OSC)
nodo(1560, 1060, 310, 190, "Doble de prueba: pagos", "[provider_sim, 127.0.0.1:8300]", dash=True)
caja(1580, 1115, 270, 115, "Pasarela de pagos", "[Python, FastAPI]",
     ["Crea la sesión de pago y avisa el", "resultado por webhook firmado."], GRIS)
nodo(840, 95, 300, 140, "Doble de prueba: correo", "[carpeta outbox de la ejecución]", dash=True)
caja(860, 148, 260, 78, "Bandeja simulada", "[archivos .eml]", ["Correos de recuperación."], GRIS)

# ------------------------------------------------------------------ Relaciones
# Navegador
flecha([(300, 665), (300, 850)], ["Descarga la interfaz"], (290, 735), "[HTTP :8080]", "end")
flecha([(320, 595), (420, 595)], ["Envía solicitudes"], (370, 568), "[HTTP/JSON]")

# Gateway
flecha([(650, 525), (650, 385), (860, 385)], ["Valida la sesión", "y enruta /auth"], (755, 345), "[HTTP/JSON]")
flecha([(680, 595), (1210, 595)], ["Enruta /api/v1 a clients, orders, inventory y payments"], (945, 585),
       "[HTTP/JSON + identidad firmada]")
flecha([(680, 640), (745, 640), (745, 755), (860, 755)], ["Enruta S30"], (802, 745), "[HTTP/GraphQL]")

# Auth
flecha([(990, 310), (990, 226)], ["Escribe el correo de recuperación"], (1000, 272), None, "start")
flecha([(1120, 340), (MX, 340)], ["Lee y escribe credenciales y sesiones"], (1540, 332), "[MongoDB, usuario propio]")
flecha([(1120, 400), (1365, 400), (1365, 510)], ["Crea el perfil al registrarse"], (1240, 392), "[HTTP/JSON]")

# GraphQL
flecha([(1120, 755), (1210, 755)], ["Consulta orders, inventory,", "payments y analytics"], (990, 835),
       "[HTTP/JSON + identidad firmada]")

# Dentro de los subsistemas
flecha([(1365, 670), (1365, 610)], ["Obtiene dirección y contacto"], (1375, 645), "[HTTP/JSON]", "start")
flecha([(1365, 770), (1365, 830)], ["Reserva stock"], (1375, 797), "[gRPC/mTLS]", "start")
flecha([(CC, 705), (1490, 705)], ["Copia pedidos", "cada 15 s"], (1545, 677))
flecha([(CC, 900), (1520, 900), (1520, 745), (1490, 745)], ["Consulta", "y confirma", "el pedido"], (1527, 795),
       None, "start")

# Subsistemas hacia sus bases (un bus que reparte a cada base)
flecha([(1850, 720), (1935, 720)], punta=False)
flecha([(1935, 505), (1935, 845)], punta=False)
for y in (505, 590, 675, 760, 845):
    flecha([(1935, y), (MX, y)])
lines(2125, 912, ["Cada subsistema lee y escribe", "solo su base"], 12, "#222", "bold")
t(2125, 942, "[MongoDB, usuario propio]", 11, "#555", italic=True)

# Vault
flecha([(1080, 1020), (1080, 1112)], ["Cada proceso privado lee solo sus secretos"], (1090, 1045),
       "[HTTP :8200, token propio]", "start")
flecha([(600, 665), (600, 1176), (880, 1176)], ["Lee sus secretos y la", "clave de firma"], (740, 1140),
       None)
t(740, 1196, "[HTTP :8200, token propio]", 11, "#555", italic=True)

# Pagos
flecha([(1800, 930), (1800, 1115)], ["Crea y verifica el pago"], (1790, 1040), "[HTTP/JSON, API key]", "end")
flecha([(1640, 1230), (1640, 1285), (480, 1285), (480, 665)],
       ["Envía el resultado del pago por webhook firmado (S24)"], (1060, 1276), None)
t(1250, 1276, "[HTTP, firma HMAC]", 11, "#555", anchor="start", italic=True)

# Leyenda
lx, ly = 40, 1060
out.append(f'<rect x="{lx}" y="{ly}" width="200" height="150" fill="#fff" stroke="#bbb"/>')
t(lx + 10, ly + 22, "Leyenda", 13, weight="bold", anchor="start")
out.append(f'<rect x="{lx+10}" y="{ly+34}" width="26" height="16" fill="{AZUL}"/>')
t(lx + 44, ly + 47, "Contenedor del sistema", 12, anchor="start")
out.append(f'<rect x="{lx+10}" y="{ly+60}" width="26" height="16" fill="{GRIS}"/>')
t(lx + 44, ly + 73, "Doble de prueba", 12, anchor="start")
out.append(f'<rect x="{lx+10}" y="{ly+86}" width="26" height="16" fill="none" stroke="#888"/>')
t(lx + 44, ly + 99, "Nodo o proceso", 12, anchor="start")
out.append(f'<path d="M{lx+10},{ly+128} L{lx+36},{ly+128}" stroke="{LINEA}" stroke-width="1.6" marker-end="url(#punta)"/>')
t(lx + 44, ly + 132, "Llamada o acceso", 12, anchor="start")

out.extend(finales)
out.append("</svg>")
open(sys.argv[1], "w", encoding="utf-8").write("\n".join(out))
