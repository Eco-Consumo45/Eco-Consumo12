"""Backend de Eco Consumo: sirve las páginas y guarda usuarios en MySQL.

Uso:
    pip install -r requirements.txt
    (copiar .env.example a .env y completar la contraseña de MySQL)
    python app.py
    abrir http://localhost:5000
"""
import os
import re
import uuid
from datetime import date, datetime

import mysql.connector
from dotenv import load_dotenv
from flask import Flask, abort, jsonify, request, send_from_directory, session
from mysql.connector import errorcode
from werkzeug.security import check_password_hash, generate_password_hash

load_dotenv()

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
EXTENSIONES_PERMITIDAS = {".html", ".css"}

CARPETA_FOTOS = os.path.join(AQUI, "uploads")
EXTENSIONES_FOTO = {".png", ".jpg", ".jpeg", ".webp"}
DISENOS = {f"diseno{i}" for i in range(1, 8)}
FOTO_POR_DEFECTO = {"tipo": "diseno", "valor": "diseno1"}

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "cambiame-por-una-clave-larga")
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024


def conectar():
    return mysql.connector.connect(
        host=os.environ.get("DB_HOST", "localhost"),
        user=os.environ.get("DB_USER", "root"),
        password=os.environ.get("DB_PASSWORD", ""),
        database=os.environ.get("DB_NAME", "eco_consumo"),
    )


def parsear_fecha(texto):
    """Convierte DD/MM/AA en una fecha. Devuelve None si no es válida."""
    try:
        fecha = datetime.strptime(texto, "%d/%m/%y").date()
        if fecha > date.today():
            fecha = fecha.replace(year=fecha.year - 100)
        return fecha
    except ValueError:
        return None


def error(mensaje, codigo=400):
    return jsonify(ok=False, error=mensaje), codigo


@app.errorhandler(413)
def foto_muy_pesada(_):
    return error("La foto es muy pesada (máximo 5 MB).", 413)


@app.post("/foto")
def foto():
    """Paso 1: guarda en la sesión la foto elegida (archivo o diseño)."""
    archivo = request.files.get("foto")
    diseno = request.form.get("diseno", "")

    if archivo and archivo.filename:
        ext = os.path.splitext(archivo.filename)[1].lower()
        if ext not in EXTENSIONES_FOTO:
            return error("Formato no válido. Usá png, jpg, jpeg o webp.")
        os.makedirs(CARPETA_FOTOS, exist_ok=True)
        nombre_archivo = f"{uuid.uuid4().hex}{ext}"
        archivo.save(os.path.join(CARPETA_FOTOS, nombre_archivo))
        session["foto"] = {"tipo": "galeria", "valor": nombre_archivo}
    elif diseno in DISENOS:
        session["foto"] = {"tipo": "diseno", "valor": diseno}
    else:
        return error("Subí una foto o elegí uno de los diseños.")

    return jsonify(ok=True, redirigir="paso2.html")


@app.get("/uploads/<nombre>")
def foto_subida(nombre):
    return send_from_directory(CARPETA_FOTOS, nombre)


@app.post("/registro")
def registro():
    f = request.form
    nombre = f.get("nombre", "").strip()
    apellido = f.get("apellido", "").strip()
    nacimiento = f.get("nacimiento", "").strip()
    mail = f.get("mail", "").strip()
    usuario = f.get("usuario", "").strip()
    clave = f.get("clave", "")
    direccion = f.get("direccion", "").strip()

    if not all([nombre, apellido, nacimiento, mail, usuario, clave, direccion]):
        return error("Completá todos los campos.")

    fecha = parsear_fecha(nacimiento)
    if fecha is None:
        return error("La fecha de nacimiento debe tener el formato DD/MM/AA.")

    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", mail):
        return error("El mail no es válido.")

    if not re.search(r"\d", clave) or not re.search(r"[A-Z]", clave):
        return error("La contraseña necesita al menos 1 número y 1 mayúscula.")

    foto_elegida = session.get("foto", FOTO_POR_DEFECTO)

    con = None
    try:
        con = conectar()
        cur = con.cursor()
        cur.execute(
            "INSERT INTO usuarios "
            "(nombre, apellido, fecha_nacimiento, mail, usuario, clave_hash, direccion, "
            "foto_tipo, foto_valor) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (nombre, apellido, fecha, mail, usuario,
             generate_password_hash(clave), direccion,
             foto_elegida["tipo"], foto_elegida["valor"]),
        )
        con.commit()
        session.pop("foto", None)
        session["usuario_id"] = cur.lastrowid
    except mysql.connector.Error as e:
        if e.errno == errorcode.ER_DUP_ENTRY:
            if "uq_usuarios_mail" in str(e.msg):
                return error("Ya existe una cuenta con ese mail.", 409)
            return error("Ese nombre de usuario ya está en uso.", 409)
        app.logger.exception("Error de MySQL en /registro")
        return error("No se pudo guardar la cuenta. Probá de nuevo.", 500)
    finally:
        if con is not None and con.is_connected():
            con.close()

    return jsonify(ok=True, redirigir="bienvenida.html")


@app.post("/login")
def login():
    datos = request.get_json(silent=True) or request.form
    identificador = (datos.get("identificador") or "").strip()
    clave = datos.get("clave") or ""

    if not identificador or not clave:
        return error("Completá tu mail o usuario y tu contraseña.")

    con = None
    try:
        con = conectar()
        cur = con.cursor()
        cur.execute(
            "SELECT id, clave_hash FROM usuarios WHERE mail = %s OR usuario = %s LIMIT 1",
            (identificador, identificador),
        )
        fila = cur.fetchone()
    except mysql.connector.Error:
        app.logger.exception("Error de MySQL en /login")
        return error("No se pudo iniciar sesión. Probá de nuevo.", 500)
    finally:
        if con is not None and con.is_connected():
            con.close()

    if fila is None or not check_password_hash(fila[1], clave):
        return error("Usuario o contraseña incorrectos.", 401)

    session["usuario_id"] = fila[0]
    return jsonify(ok=True, redirigir="bienvenida.html")


@app.get("/")
def inicio():
    return send_from_directory(RAIZ, "index.html")


@app.get("/<path:nombre>")
def paginas(nombre):
    if os.path.dirname(nombre) or os.path.splitext(nombre)[1] not in EXTENSIONES_PERMITIDAS:
        abort(404)
    return send_from_directory(RAIZ, nombre)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
