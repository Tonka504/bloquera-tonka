# app.py - Backend Flask API para Bloquera Tonka PWA
# Adaptado para Render (Production)
import sqlite3
import os
import json
from datetime import datetime
from io import BytesIO
from flask import Flask, render_template, jsonify, request, send_file, send_from_directory
from flask_cors import CORS

# Para generar PDFs - opcional
try:
    from reportlab.lib.pagesizes import letter, A4
    from reportlab.pdfgen import canvas
    from reportlab.lib import colors
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import inch
    REPORTLAB_AVAILABLE = True
    print("[INFO] ReportLab cargado correctamente")
except ImportError as e:
    REPORTLAB_AVAILABLE = False
    print(f"[ADVERTENCIA] ReportLab no disponible: {e}")
    print("[INFO] Los PDFs no funcionarán, pero el resto de la app sí")

# Base de datos y rutas
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "database.db")
FACTURAS_DIR = os.path.join(BASE_DIR, "facturas")
os.makedirs(FACTURAS_DIR, exist_ok=True)

app = Flask(__name__, static_folder='static', template_folder='templates')
app.secret_key = 'bloquera-tonka-secret-key-2024'
CORS(app)

# ============================================================
# FUNCIONES AUXILIARES
# ============================================================

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS historial_facturas (
            num_factura INTEGER PRIMARY KEY AUTOINCREMENT, 
            fecha_despacho TEXT, 
            cliente TEXT,
            producto TEXT, 
            cantidad INTEGER, 
            total_venta REAL, 
            estado TEXT DEFAULT 'Pagado',
            anticipo REAL DEFAULT 0.0, 
            saldo_pendiente REAL DEFAULT 0.0,
            identidad TEXT DEFAULT '',
            rtn TEXT DEFAULT '',
            telefono TEXT DEFAULT '',
            tipo_factura TEXT DEFAULT 'Normal',
            isv REAL DEFAULT 0.0,
            direccion TEXT DEFAULT 'SANTA BARBARA, S.B., HONDURAS',
            tipo_impuesto TEXT DEFAULT 'Producto Gravado (15%)'
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS inventario (
            material TEXT PRIMARY KEY,
            cantidad REAL DEFAULT 0.0
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS configuracion (
            clave TEXT PRIMARY KEY,
            valor TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS pedidos (
            id INTEGER PRIMARY KEY AUTOINCREMENT, 
            fecha TEXT, 
            cliente TEXT,
            producto TEXT, 
            cantidad INTEGER, 
            precio_unitario REAL, 
            estado TEXT, 
            anticipo REAL
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS gastos (
            id INTEGER PRIMARY KEY AUTOINCREMENT, 
            fecha TEXT, 
            descripcion TEXT, 
            categoria TEXT, 
            monto REAL
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS usuarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            nombre TEXT NOT NULL,
            rol TEXT DEFAULT 'operario',
            activo INTEGER DEFAULT 1
        )
    """)

    cursor.execute("SELECT COUNT(*) FROM usuarios WHERE username = 'admin'")
    if cursor.fetchone()[0] == 0:
        cursor.execute("""
            INSERT INTO usuarios (username, password, nombre, rol) 
            VALUES (?, ?, ?, ?)
        """, ('admin', 'admin123', 'Administrador', 'admin'))

    cursor.execute("SELECT COUNT(*) FROM usuarios WHERE username = 'operario'")
    if cursor.fetchone()[0] == 0:
        cursor.execute("""
            INSERT INTO usuarios (username, password, nombre, rol) 
            VALUES (?, ?, ?, ?)
        """, ('operario', 'operario123', 'Operario', 'operario'))

    cursor.execute("SELECT COUNT(*) FROM configuracion")
    if cursor.fetchone()[0] == 0:
        cursor.executemany("INSERT INTO configuracion (clave, valor) VALUES (?, ?)", [
            ('bloques_por_bolsa', '42.0'),
            ('arena_por_100_bloques', '0.40')
        ])

    materiales = ['cemento_bolsas', 'arena_m3', 'bloque_de_4"_estándar', 'bloque_de_5"_estándar', 'bloque_de_6"_estándar']
    for mat in materiales:
        cursor.execute("SELECT COUNT(*) FROM inventario WHERE material = ?", (mat,))
        if cursor.fetchone()[0] == 0:
            cursor.execute("INSERT INTO inventario (material, cantidad) VALUES (?, 0.0)", (mat,))

    conn.commit()
    conn.close()

def map_producto_a_key(producto):
    return str(producto).lower().strip().replace(" ", "_")

def get_config():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT clave, valor FROM configuracion")
    config = dict(cursor.fetchall())
    conn.close()
    return config

def numero_a_letras(numero):
    unidades = ["", "UN", "DOS", "TRES", "CUATRO", "CINCO", "SEIS", "SIETE", "OCHO", "NUEVE"]
    decenas = ["", "DIEZ", "VEINTE", "TREINTA", "CUARENTA", "CINCUENTA", "SESENTA", "SETENTA", "OCHENTA", "NOVENTA"]
    especiales = {11: "ONCE", 12: "DOCE", 13: "TRECE", 14: "CATORCE", 15: "QUINCE",
                  16: "DIECISEIS", 17: "DIECISIETE", 18: "DIECIOCHO", 19: "DIECINUEVE"}
    centenas = ["", "CIENTO", "DOSCIENTOS", "TRESCIENTOS", "CUATROCIENTOS", "QUINIENTOS",
                "SEISCIENTOS", "SETECIENTOS", "OCHOCIENTOS", "NOVECIENTOS"]

    entero = int(numero)
    centavos = int(round((numero - entero) * 100))

    if entero == 0:
        texto = "CERO"
    elif entero == 100:
        texto = "CIEN"
    else:
        partes = []
        m = entero // 1000
        if m > 0:
            if m == 1: partes.append("MIL")
            else: partes.append(f"{unidades[m]} MIL")
        c = (entero % 1000) // 100
        if c > 0: partes.append(centenas[c])
        d = (entero % 100) // 10
        u = entero % 10
        opcion_esp = d * 10 + u
        if opcion_esp in especiales:
            partes.append(especiales[opcion_esp])
        else:
            if d > 0:
                if d == 2 and u > 0: partes.append(f"VEINTI{unidades[u]}")
                elif u > 0: partes.append(f"{decenas[d]} Y {unidades[u]}")
                else: partes.append(decenas[d])
            elif u > 0:
                partes.append(unidades[u])
        texto = " ".join([p for p in partes if p])

    return f"{texto} LEMPIRAS CON {centavos:02d}/100 L.E."

def generar_factura_pdf(datos_factura):
    if not REPORTLAB_AVAILABLE:
        print("[PDF] ReportLab no disponible, no se puede generar PDF")
        return None
    try:
        num_factura = datos_factura["num_factura"]
        fecha = datos_factura["fecha_despacho"]
        cliente = datos_factura["cliente"]
        producto = datos_factura["producto"]
        cantidad = datos_factura["cantidad"]
        total_venta = datos_factura["total_venta"]
        estado = str(datos_factura["estado"]).lower().strip()
        anticipo = datos_factura.get("anticipo", 0.0)
        saldo_pendiente = datos_factura.get("saldo", 0.0)
        identidad = datos_factura.get("identidad", "")
        rtn_cliente = datos_factura.get("rtn", "")
        direccion_cliente = datos_factura.get("direccion", "SANTA BARBARA, S.B., HONDURAS")

        es_exonerado = "Exonerado" in str(datos_factura.get("tipo_impuesto", ""))

        if es_exonerado:
            importe_exonerado = total_venta
            importe_exento = 0.0
            importe_gravado = 0.0
            isv_15 = 0.0
        else:
            importe_exonerado = 0.0
            importe_exento = 0.0
            importe_gravado = total_venta / 1.15
            isv_15 = total_venta - importe_gravado

        nombre_archivo = f"Factura_Fiscal_{num_factura:06d}.pdf"
        ruta_completa = os.path.join(FACTURAS_DIR, nombre_archivo)

        c = canvas.Canvas(ruta_completa, pagesize=letter)
        c.setFont("Helvetica-Bold", 15)
        c.drawString(40, 750, "BLOQUERA TONKA")
        c.setFont("Helvetica-Bold", 9)
        c.drawString(40, 736, "PROP. LUIS FERNANDO MERINO PAZ")
        c.setFont("Helvetica", 9)
        c.drawString(40, 723, "R.T.N. 16012005002658, TELEFONO: +504 9359-8781")
        c.drawString(40, 710, "BARRIO EL CALVARIO, CALLE PRINCIPAL, SANTA BARBARA, S.B., HONDURAS.")
        c.drawString(40, 697, "Email: lmeinopaz@gmail.com")
        c.setFont("Helvetica-Bold", 8)
        c.drawString(40, 684, "CAI: 75317E-967A78-B44880-716540-536786-6A")

        c.setStrokeColorRGB(0, 0, 0)
        c.setLineWidth(1)
        c.rect(380, 680, 190, 85, fill=False, stroke=True)
        c.setFont("Helvetica-Bold", 12)
        c.drawCentredString(475, 748, "F  A  C  T  U  R  A")
        c.setFont("Helvetica", 9)
        c.drawCentredString(475, 734, "000-001-01-00")
        c.setFont("Helvetica-Bold", 14)
        c.setFillColorRGB(0.8, 0, 0)
        num_espaciado = " ".join(f"{num_factura:06d}")
        c.drawCentredString(475, 715, num_espaciado)
        c.setFillColorRGB(0, 0, 0)
        c.setFont("Helvetica", 9)
        chk_contado = "( X )" if (estado == "pagado" or saldo_pendiente == 0) else "(   )"
        chk_credito = "( X )" if (estado != "pagado" and saldo_pendiente > 0) else "(   )"
        c.drawString(395, 693, f"{chk_contado} CONTADO")
        c.drawString(490, 693, f"{chk_credito} CREDITO")

        c.rect(40, 600, 530, 70, fill=False, stroke=True)
        c.line(40, 652, 570, 652)
        c.line(40, 635, 570, 635)
        c.line(40, 618, 570, 618)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(45, 657, "LUGAR Y FECHA:")
        c.drawString(45, 641, "CLIENTE:")
        c.drawString(45, 623, "R.T.N.:")
        c.drawString(45, 605, "DIRECCION:")
        c.setFont("Helvetica", 9)
        c.drawString(140, 657, f"SANTA BARBARA SB,   {fecha}")
        c.drawString(100, 641, str(cliente).upper())
        c.drawString(90, 623, str(rtn_cliente if rtn_cliente else (identidad if identidad else "X-X-X")))
        c.drawString(110, 605, str(direccion_cliente).upper())

        c.rect(40, 575, 530, 18, fill=False, stroke=True)
        c.setFont("Helvetica-Bold", 8)
        c.drawString(45, 580, "CANT.")
        c.drawString(95, 580, "DESCRIPCION")
        c.drawRightString(400, 580, "P. UNT")
        c.drawCentredString(465, 584, "DESC. Y REBAJAS")
        c.drawCentredString(465, 576, "OTORGADAS")
        c.drawRightString(565, 580, "TOTAL")
        c.line(90, 240, 90, 593)
        c.line(340, 240, 340, 593)
        c.line(415, 240, 415, 593)
        c.line(515, 240, 515, 593)
        c.rect(40, 240, 530, 335, fill=False, stroke=True)

        precio_unitario = (total_venta / 1.15) / cantidad if (not es_exonerado and cantidad > 0) else (total_venta / cantidad if cantidad > 0 else total_venta)
        subtotal_renglon = total_venta / 1.15 if not es_exonerado else total_venta

        c.setFont("Helvetica", 9)
        c.drawCentredString(65, 555, str(cantidad))
        c.drawString(100, 555, str(producto).replace("_", " ").upper())
        c.drawRightString(405, 555, f"L. {precio_unitario:.2f}")
        c.drawCentredString(465, 555, "L. 0.00")
        c.drawRightString(565, 555, f"L. {subtotal_renglon:.2f}")

        c.rect(40, 165, 290, 65, fill=False, stroke=True)
        c.line(40, 208, 330, 208)
        c.line(40, 186, 330, 186)
        c.setFont("Helvetica-Bold", 8)
        c.drawString(45, 214, "CONSTANCIA DE REG. EXONERADO")
        c.drawString(45, 192, "ORDEN DE COMPRA EXENTA")
        c.drawString(45, 171, "NUMERO DE REGISTRO S.A.G")

        c.rect(340, 95, 230, 135, fill=False, stroke=True)
        for i in range(1, 7):
            c.line(340, 95 + (i * 19.2), 570, 95 + (i * 19.2))
        c.line(480, 95, 480, 230)
        c.setFont("Helvetica-Bold", 8)
        c.drawString(345, 216, "IMPORTE EXONERADO")
        c.drawString(345, 197, "IMPORTE EXENTO")
        c.drawString(345, 178, "IMPORTE GRAVADO 15%")
        c.drawString(345, 159, "IMPORTE GRAVADO 18%")
        c.drawString(345, 140, "15% IMP. S./VTAS")
        c.drawString(345, 121, "18% IMP. S./VTAS")
        c.drawString(345, 102, "TOTAL A PAGAR")
        for y_l in [216, 197, 178, 159, 140, 121, 102]:
            c.drawString(485, y_l, "L.")
        c.setFont("Helvetica", 8)
        c.drawRightString(565, 216, f"{importe_exonerado:.2f}")
        c.drawRightString(565, 197, f"{importe_exento:.2f}")
        c.drawRightString(565, 178, f"{importe_gravado:.2f}")
        c.drawRightString(565, 159, "0.00")
        c.drawRightString(565, 140, f"{isv_15:.2f}")
        c.drawRightString(565, 121, "0.00")
        c.setFont("Helvetica-Bold", 9)
        c.drawRightString(565, 102, f"{total_venta:.2f}")

        c.setFont("Helvetica-Bold", 8.5)
        texto_letras = numero_a_letras(total_venta)
        c.drawString(40, 145, f"SON: {texto_letras}")

        c.setFont("Helvetica-Bold", 8)
        c.drawString(40, 75, "Original. Cliente Copia: Emisor")
        c.drawCentredString(300, 75, "LA FACTURA ES BENEFICIO DE TODOS, EXIJALA")
        c.setFont("Helvetica", 7.5)
        c.drawString(40, 60, "000-001-01-00000001  -  00-001-01-00000300")
        c.drawString(40, 48, "Fech. recepcion 31-01-2023 - limite Emision - 31-01-2024")

        c.showPage()
        c.save()
        print(f"[PDF] Factura generada: {ruta_completa}")
        return ruta_completa
    except Exception as e:
        print(f"[PDF] Error al generar factura: {e}")
        import traceback
        traceback.print_exc()
        return None

def generar_reporte_ventas_pdf():
    if not REPORTLAB_AVAILABLE:
        return None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT num_factura, fecha_despacho, cliente, producto, cantidad, total_venta, estado, saldo_pendiente FROM historial_facturas ORDER BY num_factura DESC")
        facturas = cursor.fetchall()
        conn.close()

        buffer = BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=letter, rightMargin=36, leftMargin=36, topMargin=36, bottomMargin=36)
        elements = []
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle('CustomTitle', parent=styles['Heading1'], fontSize=18, textColor=colors.HexColor('#1a1a2e'), spaceAfter=30, alignment=1)
        elements.append(Paragraph("BLOQUERA TONKA - REPORTE DE VENTAS", title_style))
        elements.append(Spacer(1, 20))
        elements.append(Paragraph(f"<b>Fecha:</b> {datetime.now().strftime('%d/%m/%Y %H:%M')}", styles['Normal']))
        elements.append(Spacer(1, 20))

        if facturas:
            data = [['Nº', 'Fecha', 'Cliente', 'Producto', 'Cant.', 'Total', 'Estado', 'Saldo']]
            for f in facturas:
                data.append([str(f[0]), f[1], f[2][:20], f[3][:15], str(f[4]), f"L.{f[5]:,.2f}", f[6], f"L.{f[7]:,.2f}"])
            table = Table(data, colWidths=[0.5*inch, 1.0*inch, 1.5*inch, 1.2*inch, 0.5*inch, 1.0*inch, 0.8*inch, 1.0*inch])
            table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e8a87c')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('FONTSIZE', (0, 0), (-1, 0), 10),
                ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
                ('BACKGROUND', (0, 1), (-1, -1), colors.beige),
                ('GRID', (0, 0), (-1, -1), 1, colors.black),
                ('FONTSIZE', (0, 1), (-1, -1), 8),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ]))
            elements.append(table)
            total_ventas = sum(f[5] for f in facturas)
            total_saldo = sum(f[7] for f in facturas)
            elements.append(Spacer(1, 20))
            elements.append(Paragraph(f"<b>Total Ventas:</b> L.{total_ventas:,.2f}", styles['Normal']))
            elements.append(Paragraph(f"<b>Total por Cobrar:</b> L.{total_saldo:,.2f}", styles['Normal']))
        else:
            elements.append(Paragraph("No hay ventas registradas", styles['Normal']))

        doc.build(elements)
        buffer.seek(0)
        return buffer
    except Exception as e:
        print(f"[PDF] Error reporte ventas: {e}")
        return None

def generar_reporte_gastos_pdf():
    if not REPORTLAB_AVAILABLE:
        return None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT id, fecha, descripcion, categoria, monto FROM gastos ORDER BY id DESC")
        gastos = cursor.fetchall()
        conn.close()

        buffer = BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=letter, rightMargin=36, leftMargin=36, topMargin=36, bottomMargin=36)
        elements = []
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle('CustomTitle', parent=styles['Heading1'], fontSize=18, textColor=colors.HexColor('#1a1a2e'), spaceAfter=30, alignment=1)
        elements.append(Paragraph("BLOQUERA TONKA - REPORTE DE GASTOS", title_style))
        elements.append(Spacer(1, 20))
        elements.append(Paragraph(f"<b>Fecha:</b> {datetime.now().strftime('%d/%m/%Y %H:%M')}", styles['Normal']))
        elements.append(Spacer(1, 20))

        if gastos:
            data = [['ID', 'Fecha', 'Descripcion', 'Categoria', 'Monto']]
            for g in gastos:
                data.append([str(g[0]), g[1], g[2][:25], g[3], f"L.{g[4]:,.2f}"])
            table = Table(data, colWidths=[0.5*inch, 1.0*inch, 2.5*inch, 1.5*inch, 1.0*inch])
            table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e74c3c')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('FONTSIZE', (0, 0), (-1, 0), 10),
                ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
                ('BACKGROUND', (0, 1), (-1, -1), colors.beige),
                ('GRID', (0, 0), (-1, -1), 1, colors.black),
                ('FONTSIZE', (0, 1), (-1, -1), 8),
            ]))
            elements.append(table)
            total_gastos = sum(g[4] for g in gastos)
            elements.append(Spacer(1, 20))
            elements.append(Paragraph(f"<b>Total Gastos:</b> L.{total_gastos:,.2f}", styles['Normal']))
        else:
            elements.append(Paragraph("No hay gastos registrados", styles['Normal']))

        doc.build(elements)
        buffer.seek(0)
        return buffer
    except Exception as e:
        print(f"[PDF] Error reporte gastos: {e}")
        return None

# ============================================================
# FUNCIONES DE NEGOCIO
# ============================================================

def get_pedidos():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, fecha, cliente, producto, cantidad, precio_unitario, estado, anticipo FROM pedidos ORDER BY id DESC")
    datos = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return datos

def get_facturas():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT num_factura, fecha_despacho, cliente, producto, cantidad, total_venta, estado, saldo_pendiente FROM historial_facturas ORDER BY num_factura DESC")
    datos = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return datos

def get_gastos():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, fecha, descripcion, categoria, monto FROM gastos ORDER BY id DESC")
    datos = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return datos

def get_inventario():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT material, cantidad FROM inventario")
    inv = dict(cursor.fetchall())
    conn.close()
    return inv

def get_deudores():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT cliente, SUM(saldo_pendiente) as deuda FROM historial_facturas WHERE saldo_pendiente > 0 GROUP BY cliente ORDER BY SUM(saldo_pendiente) DESC")
    datos = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return datos

def add_pedido(cliente, producto, cantidad, precio, estado, anticipo):
    conn = get_db_connection()
    cursor = conn.cursor()
    fecha = datetime.now().strftime("%d/%m/%Y")
    cursor.execute("INSERT INTO pedidos (fecha, cliente, producto, cantidad, precio_unitario, estado, anticipo) VALUES (?, ?, ?, ?, ?, ?, ?)", (fecha, cliente, producto, cantidad, precio, estado, anticipo))
    conn.commit()
    conn.close()
    return True

def delete_pedido(id_pedido):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM pedidos WHERE id = ?", (id_pedido,))
    conn.commit()
    conn.close()
    return True

def despachar_pedido(id_pedido, identidad, rtn, telefono, tipo_impuesto, direccion):
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT fecha, cliente, producto, cantidad, precio_unitario, estado, anticipo FROM pedidos WHERE id = ?", (id_pedido,))
    pedido = cursor.fetchone()
    if not pedido:
        conn.close()
        return {"exito": False, "mensaje": "Pedido no encontrado"}

    fecha_orig, cliente, producto, cantidad, precio_uni, estado, anticipo = pedido
    key_bloque = map_producto_a_key(producto)

    cursor.execute("SELECT cantidad FROM inventario WHERE material = ?", (key_bloque,))
    res = cursor.fetchone()
    stock = res[0] if res else 0

    if stock < cantidad:
        conn.close()
        return {"exito": False, "mensaje": f"STOCK_INSUFICIENTE: Se necesitan {cantidad} bloques, solo hay {stock} disponibles"}

    subtotal = cantidad * precio_uni
    isv = 0.0
    if tipo_impuesto == "Producto Gravado (15%)":
        isv = subtotal * 0.15
    total_venta = subtotal + isv

    saldo = total_venta - anticipo if estado == "Anticipo" else (total_venta if estado == "Credito" else 0.0)
    fecha_despacho = datetime.now().strftime("%d/%m/%Y")

    cursor.execute("""
        INSERT INTO historial_facturas 
        (fecha_despacho, cliente, producto, cantidad, total_venta, estado, anticipo, saldo_pendiente, 
         identidad, rtn, telefono, tipo_factura, isv, direccion, tipo_impuesto)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (fecha_despacho, cliente, producto, cantidad, total_venta, estado, anticipo, saldo,
          identidad, rtn, telefono, "Normal", isv, direccion, tipo_impuesto))

    num_factura = cursor.lastrowid
    cursor.execute("UPDATE inventario SET cantidad = max(0, cantidad - ?) WHERE material = ?", (cantidad, key_bloque))
    cursor.execute("DELETE FROM pedidos WHERE id = ?", (id_pedido,))
    conn.commit()

    factura_data = {
        "exito": True,
        "num_factura": num_factura,
        "fecha_despacho": fecha_despacho,
        "cliente": cliente,
        "producto": producto,
        "cantidad": cantidad,
        "precio_unitario": precio_uni,
        "total_venta": total_venta,
        "estado": estado,
        "anticipo": anticipo,
        "saldo": saldo,
        "isv": isv,
        "identidad": identidad,
        "rtn": rtn,
        "telefono": telefono,
        "tipo_impuesto": tipo_impuesto,
        "direccion": direccion,
        "tipo_factura": "Normal"
    }

    pdf_path = generar_factura_pdf(factura_data)
    factura_data["pdf_path"] = pdf_path
    factura_data["pdf_filename"] = os.path.basename(pdf_path) if pdf_path else None

    conn.close()
    return factura_data

def add_gasto(descripcion, categoria, monto):
    conn = get_db_connection()
    cursor = conn.cursor()
    fecha = datetime.now().strftime("%d/%m/%Y")
    cursor.execute("INSERT INTO gastos (fecha, descripcion, categoria, monto) VALUES (?, ?, ?, ?)", (fecha, descripcion, categoria, monto))
    conn.commit()
    conn.close()
    return True

def delete_gasto(gid):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM gastos WHERE id = ?", (gid,))
    conn.commit()
    conn.close()
    return True

def add_material(cemento, arena, costo_cemento, costo_arena):
    conn = get_db_connection()
    cursor = conn.cursor()
    fecha = datetime.now().strftime("%d/%m/%Y")

    if cemento > 0:
        cursor.execute("UPDATE inventario SET cantidad = cantidad + ? WHERE material = 'cemento_bolsas'", (cemento,))
        if costo_cemento > 0:
            cursor.execute("INSERT INTO gastos (fecha, descripcion, categoria, monto) VALUES (?, ?, ?, ?)", (fecha, f"Abastecimiento: {int(cemento)} bolsas Cemento", "Materia Prima", costo_cemento))

    if arena > 0:
        cursor.execute("UPDATE inventario SET cantidad = cantidad + ? WHERE material = 'arena_m3'", (arena,))
        if costo_arena > 0:
            cursor.execute("INSERT INTO gastos (fecha, descripcion, categoria, monto) VALUES (?, ?, ?, ?)", (fecha, f"Abastecimiento: {arena} m3 Arena", "Materia Prima", costo_arena))

    conn.commit()
    conn.close()
    return True

def produce(producto, cantidad):
    cfg = get_config()
    try:
        bloques_p_b = float(cfg.get('bloques_por_bolsa', 42.0))
        arena_100 = float(cfg.get('arena_por_100_bloques', 0.40))
    except:
        bloques_p_b, arena_100 = 42.0, 0.40

    cemento_necesario = cantidad / bloques_p_b
    arena_necesaria = (cantidad * arena_100) / 100.0

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT material, cantidad FROM inventario")
    inv = dict(cursor.fetchall())

    if inv.get('cemento_bolsas', 0) < cemento_necesario or inv.get('arena_m3', 0) < arena_necesaria:
        conn.close()
        return False, cemento_necesario, arena_necesaria

    key_bloque = map_producto_a_key(producto)
    cursor.execute("UPDATE inventario SET cantidad = max(0, cantidad - ?) WHERE material = 'cemento_bolsas'", (cemento_necesario,))
    cursor.execute("UPDATE inventario SET cantidad = max(0, cantidad - ?) WHERE material = 'arena_m3'", (arena_necesaria,))
    cursor.execute("UPDATE inventario SET cantidad = cantidad + ? WHERE material = ?", (cantidad, key_bloque))

    conn.commit()
    conn.close()
    return True, cemento_necesario, arena_necesaria

def liquidar(num_factura):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE historial_facturas SET estado = 'Pagado', saldo_pendiente = 0.0 WHERE num_factura = ?", (num_factura,))
    conn.commit()
    conn.close()
    return True

def save_config(rendimiento, arena):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE configuracion SET valor = ? WHERE clave = 'bloques_por_bolsa'", (rendimiento,))
    cursor.execute("UPDATE configuracion SET valor = ? WHERE clave = 'arena_por_100_bloques'", (arena,))
    conn.commit()
    conn.close()
    return True

def verificar_usuario(username, password):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, nombre, rol FROM usuarios WHERE username = ? AND password = ? AND activo = 1", (username, password))
    usuario = cursor.fetchone()
    conn.close()
    return dict(usuario) if usuario else None

# ============================================================
# RUTAS FLASK
# ============================================================

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/manifest.json')
def manifest():
    return send_from_directory('static', 'manifest.json', mimetype='application/json')

@app.route('/service-worker.js')
def service_worker():
    return send_from_directory('static', 'service-worker.js', mimetype='application/javascript')

@app.route('/favicon.ico')
def favicon():
    return send_from_directory('static/icons', 'favicon.ico', mimetype='image/vnd.microsoft.icon')

@app.route('/api/login', methods=['POST'])
def login():
    data = request.get_json()
    username = data.get('username', '')
    password = data.get('password', '')
    usuario = verificar_usuario(username, password)
    if usuario:
        return jsonify({"success": True, "user": usuario})
    return jsonify({"success": False, "message": "Usuario o contraseña incorrectos"}), 401

@app.route('/api/logout', methods=['POST'])
def logout():
    return jsonify({"success": True})

@app.route('/api/pedidos', methods=['GET'])
def api_get_pedidos():
    return jsonify(get_pedidos())

@app.route('/api/pedidos', methods=['POST'])
def api_add_pedido():
    data = request.get_json()
    add_pedido(data['cliente'].upper(), data['producto'], data['cantidad'], data['precio'], data['estado'], data.get('anticipo', 0.0))
    return jsonify({"success": True})

@app.route('/api/pedidos/<int:id>', methods=['DELETE'])
def api_delete_pedido(id):
    delete_pedido(id)
    return jsonify({"success": True})

@app.route('/api/pedidos/<int:id>/despachar', methods=['POST'])
def api_despachar(id):
    data = request.get_json()
    result = despachar_pedido(id, data.get('identidad', ''), data.get('rtn', ''), data.get('telefono', ''), data.get('tipo_impuesto', 'Producto Gravado (15%)'), data.get('direccion', 'SANTA BARBARA, S.B., HONDURAS'))
    return jsonify(result)

@app.route('/api/facturas', methods=['GET'])
def api_get_facturas():
    return jsonify(get_facturas())

@app.route('/api/facturas/<int:num>/liquidar', methods=['POST'])
def api_liquidar(num):
    liquidar(num)
    return jsonify({"success": True})

@app.route('/api/gastos', methods=['GET'])
def api_get_gastos():
    return jsonify(get_gastos())

@app.route('/api/gastos', methods=['POST'])
def api_add_gasto():
    data = request.get_json()
    add_gasto(data['descripcion'], data['categoria'], data['monto'])
    return jsonify({"success": True})

@app.route('/api/gastos/<int:id>', methods=['DELETE'])
def api_delete_gasto(id):
    delete_gasto(id)
    return jsonify({"success": True})

@app.route('/api/inventario', methods=['GET'])
def api_get_inventario():
    return jsonify(get_inventario())

@app.route('/api/inventario/abastecer', methods=['POST'])
def api_abastecer():
    data = request.get_json()
    add_material(data.get('cemento', 0), data.get('arena', 0), data.get('costo_cemento', 0), data.get('costo_arena', 0))
    return jsonify({"success": True})

@app.route('/api/inventario/producir', methods=['POST'])
def api_producir():
    data = request.get_json()
    exito, cemento, arena = produce(data['producto'], data['cantidad'])
    return jsonify({"success": exito, "cemento_necesario": cemento, "arena_necesaria": arena})

@app.route('/api/config', methods=['GET'])
def api_get_config():
    return jsonify(get_config())

@app.route('/api/config', methods=['POST'])
def api_save_config():
    data = request.get_json()
    save_config(data['bloques_por_bolsa'], data['arena_por_100_bloques'])
    return jsonify({"success": True})

@app.route('/api/deudores', methods=['GET'])
def api_get_deudores():
    return jsonify(get_deudores())

@app.route('/api/reportes/resumen', methods=['GET'])
def api_resumen():
    facturas = get_facturas()
    gastos = get_gastos()
    ventas_total = sum(f['total_venta'] for f in facturas)
    gastos_total = sum(g['monto'] for g in gastos)
    por_cobrar = sum(f['saldo_pendiente'] for f in facturas)
    bloques_vendidos = sum(f['cantidad'] for f in facturas)
    return jsonify({"ventas_total": ventas_total, "gastos_total": gastos_total, "balance": ventas_total - gastos_total, "por_cobrar": por_cobrar, "bloques_vendidos": bloques_vendidos})

@app.route('/api/reportes/ventas/pdf', methods=['GET'])
def api_reporte_ventas_pdf():
    buffer = generar_reporte_ventas_pdf()
    if buffer:
        return send_file(buffer, mimetype='application/pdf', as_attachment=True, download_name=f'Reporte_Ventas_{datetime.now().strftime("%Y%m%d_%H%M%S")}.pdf')
    return jsonify({"error": "No se pudo generar el reporte de ventas. ReportLab puede no estar instalado."}), 500

@app.route('/api/reportes/gastos/pdf', methods=['GET'])
def api_reporte_gastos_pdf():
    buffer = generar_reporte_gastos_pdf()
    if buffer:
        return send_file(buffer, mimetype='application/pdf', as_attachment=True, download_name=f'Reporte_Gastos_{datetime.now().strftime("%Y%m%d_%H%M%S")}.pdf')
    return jsonify({"error": "No se pudo generar el reporte de gastos. ReportLab puede no estar instalado."}), 500

@app.route('/api/facturas/<int:num>/pdf', methods=['GET'])
def api_get_pdf(num):
    nombre_archivo = f"Factura_Fiscal_{num:06d}.pdf"
    ruta_completa = os.path.join(FACTURAS_DIR, nombre_archivo)
    if os.path.exists(ruta_completa):
        return send_file(ruta_completa, as_attachment=True, download_name=nombre_archivo)
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM historial_facturas WHERE num_factura = ?", (num,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return jsonify({"error": "Factura no encontrada"}), 404
    factura_data = dict(row)
    pdf_path = generar_factura_pdf(factura_data)
    if pdf_path and os.path.exists(pdf_path):
        return send_file(pdf_path, as_attachment=True, download_name=os.path.basename(pdf_path))
    return jsonify({"error": "No se pudo generar el PDF. ReportLab puede no estar instalado."}), 500

# ============================================================
# INICIALIZAR
# ============================================================

init_db()

# For Render - use gunicorn
if __name__ == '__main__':
    import socket
    try:
        hostname = socket.gethostname()
        local_ip = socket.getaddrinfo(hostname, None, socket.AF_INET)[0][4][0]
    except:
        local_ip = "No disponible"
    print("=" * 60)
    print("🏗️  BLOQUERA TONKA PWA - Render Production")
    print("=" * 60)
    print(f"🌐 Local:     http://localhost:5000")
    print(f"📱 Red WiFi:  http://{local_ip}:5000")
    print("=" * 60)
    print("Para acceder desde el telefono, ambos deben estar en la misma red WiFi")
    print("=" * 60)
    app.run(debug=False, host='0.0.0.0', port=5000)
