"""Interfaz local para mapear un JSON a Excel."""

from __future__ import annotations

import json
import os
import re
from io import BytesIO
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_file, send_from_directory

from mapeador.exportar import a_xlsx
from mapeador.lectura import decodificar, leer_json
from mapeador.nucleo import ErrorMapeo, construir_tabla, inspeccionar

RAIZ = Path(__file__).resolve().parent
app = Flask(__name__, template_folder=str(RAIZ / "templates"))


@app.get("/")
def inicio():
    return render_template("index.html")


@app.get("/ejemplos/<nombre>")
def ejemplo(nombre: str):
    if nombre != "respuesta_ok.json":
        return jsonify({"ok": False, "error": "Ejemplo no disponible."}), 404
    return send_from_directory(RAIZ / "ejemplos", nombre)


@app.post("/api/inspeccionar")
def api_inspeccionar():
    try:
        datos, perfil, _nombre, avisos = _cargar_peticion()
        resultado = inspeccionar(datos, perfil)
        if avisos:
            resultado["advertencias"] = avisos + list(resultado.get("advertencias") or [])
        return jsonify(resultado)
    except ErrorMapeo as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.post("/api/excel")
def api_excel():
    try:
        datos, perfil, nombre, _avisos = _cargar_peticion()
        tabla = construir_tabla(datos, perfil)
        contenido = a_xlsx(tabla, nombre)
    except ErrorMapeo as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    buffer = BytesIO(contenido)
    buffer.seek(0)
    return send_file(
        buffer,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=_nombre_salida(nombre, tabla.ruta),
    )


def _cargar_peticion():
    if request.is_json:
        cuerpo = request.get_json(silent=True)
        if not isinstance(cuerpo, dict) or "datos" not in cuerpo:
            raise ErrorMapeo("El cuerpo debe incluir el objeto datos.")
        perfil = cuerpo.get("perfil") or {}
        if not isinstance(perfil, dict):
            raise ErrorMapeo("El perfil debe ser un objeto.")
        return cuerpo["datos"], perfil, str(cuerpo.get("nombre") or "datos.json"), []

    subido = request.files.get("archivo")
    if subido and subido.filename:
        crudo = subido.read()
        nombre = subido.filename
    else:
        crudo = (request.form.get("texto") or "").encode("utf-8")
        nombre = request.form.get("nombre") or "pegado.json"
    if not crudo.strip():
        raise ErrorMapeo("Sube un archivo JSON o pega el contenido.")
    datos, avisos = leer_json(decodificar(crudo))

    try:
        perfil = json.loads(request.form.get("perfil") or "{}")
    except json.JSONDecodeError as exc:
        raise ErrorMapeo("El perfil de mapeo no es JSON válido.") from exc
    if not isinstance(perfil, dict):
        raise ErrorMapeo("El perfil debe ser un objeto.")
    return datos, perfil, nombre, avisos


def _nombre_salida(nombre: str, ruta: str) -> str:
    base = Path(nombre).stem or "datos"
    extra = ruta or "raiz"
    limpio = re.sub(r"[^A-Za-z0-9_-]+", "_", f"{base}_{extra}").strip("_")
    return f"{(limpio or 'mapeo')[:80]}.xlsx"


if __name__ == "__main__":
    puerto = int(os.environ.get("PORT", "8765"))
    print(f"Mapeador listo en http://127.0.0.1:{puerto}")
    app.run(host="127.0.0.1", port=puerto, debug=False)
