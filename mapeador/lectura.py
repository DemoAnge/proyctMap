"""Lee JSON estricto y también respuestas casi JSON."""

from __future__ import annotations

import json

from mapeador.nucleo import ErrorMapeo


def decodificar(crudo: bytes) -> str:
    if crudo.startswith((b"\xff\xfe", b"\xfe\xff")):
        return crudo.decode("utf-16")
    if b"\x00" in crudo[:8]:
        for codec in ("utf-16", "utf-16-le", "utf-16-be"):
            try:
                return crudo.decode(codec)
            except UnicodeDecodeError:
                continue
    for codec in ("utf-8-sig", "latin-1"):
        try:
            return crudo.decode(codec)
        except UnicodeDecodeError:
            continue
    raise ErrorMapeo("No pude leer la codificación del archivo.")


def leer_json(texto: str) -> tuple[object, list[str]]:
    bruto = texto.lstrip("\ufeff").strip()
    if bruto.startswith(")]}',"):
        bruto = bruto[5:].strip()
    datos, sobra = _intentar(bruto)
    if datos is not None:
        avisos = []
        if sobra:
            avisos.append("Había texto después del JSON y no se usó.")
        return datos, avisos

    reparado, ajustes = _reparar(bruto)
    datos, sobra = _intentar(reparado)
    if datos is None:
        raise ErrorMapeo(_mensaje(sobra if isinstance(sobra, json.JSONDecodeError) else None))
    avisos = []
    if ajustes:
        avisos.append("Ajusté el archivo para poder leerlo: " + ", ".join(ajustes) + ".")
    if sobra:
        avisos.append("Había texto después del JSON y no se usó.")
    return datos, avisos


def _intentar(texto: str):
    texto = texto.strip()
    if not texto:
        return None, json.JSONDecodeError("Expecting value", texto, 0)
    try:
        return json.loads(texto), False
    except json.JSONDecodeError as error:
        try:
            datos, fin = json.JSONDecoder().raw_decode(texto)
        except json.JSONDecodeError:
            return None, error
        resto = texto[fin:].strip()
        if resto and isinstance(datos, (dict, list)):
            return datos, True
        return None, error


def _reparar(texto: str) -> tuple[str, list[str]]:
    ajustes = []
    sin_puntos, quito_puntos = _quitar_fuera_de_cadenas(texto, _saltar_suspensivos)
    if quito_puntos:
        ajustes.append("puntos suspensivos")
    sin_comas, quito_comas = _quitar_comas_finales(sin_puntos)
    if quito_comas:
        ajustes.append("comas de más")
    envuelto, quito_llave = _envolver(sin_comas)
    if quito_llave:
        ajustes.append("la llave { del inicio")
    return envuelto, ajustes


def _saltar_suspensivos(texto: str, indice: int):
    if texto.startswith("...", indice):
        return indice + 3
    if texto.startswith("…", indice):
        siguiente = indice + 1
        if siguiente < len(texto) and texto[siguiente] == ".":
            siguiente += 1
        return siguiente
    return None


def _quitar_fuera_de_cadenas(texto: str, saltar) -> tuple[str, bool]:
    salida = []
    indice = 0
    cambio = False
    en_cadena = False
    escape = False
    while indice < len(texto):
        caracter = texto[indice]
        if en_cadena:
            salida.append(caracter)
            if escape:
                escape = False
            elif caracter == "\\":
                escape = True
            elif caracter == '"':
                en_cadena = False
            indice += 1
            continue
        if caracter == '"':
            en_cadena = True
            salida.append(caracter)
            indice += 1
            continue
        salto = saltar(texto, indice)
        if salto is not None:
            cambio = True
            indice = salto
            continue
        salida.append(caracter)
        indice += 1
    return "".join(salida), cambio


def _quitar_comas_finales(texto: str) -> tuple[str, bool]:
    salida = []
    indice = 0
    cambio = False
    en_cadena = False
    escape = False
    while indice < len(texto):
        caracter = texto[indice]
        if en_cadena:
            salida.append(caracter)
            if escape:
                escape = False
            elif caracter == "\\":
                escape = True
            elif caracter == '"':
                en_cadena = False
            indice += 1
            continue
        if caracter == '"':
            en_cadena = True
            salida.append(caracter)
            indice += 1
            continue
        if caracter == ",":
            siguiente = indice + 1
            while siguiente < len(texto) and texto[siguiente] in " \t\r\n":
                siguiente += 1
            if siguiente < len(texto) and texto[siguiente] in "}]":
                cambio = True
                indice += 1
                continue
        salida.append(caracter)
        indice += 1
    return "".join(salida), cambio


def _envolver(texto: str) -> tuple[str, bool]:
    limpio = texto.strip()
    if not limpio or limpio[0] in "{[":
        return limpio, False
    inicio_objeto = limpio.find("{")
    inicio_lista = limpio.find("[")
    candidatos = [posicion for posicion in (inicio_objeto, inicio_lista) if posicion > 0]
    if limpio[0] != '"' and candidatos:
        return limpio[min(candidatos) :], True
    if limpio[0] == '"':
        if not limpio.endswith("}"):
            limpio = limpio + "\n}"
        return "{\n" + limpio, True
    return limpio, False


def _mensaje(error: json.JSONDecodeError | None) -> str:
    if error is None or not error.msg:
        return "No pude leer el archivo como JSON. Revisa las llaves y las comas."
    return (
        f"No pude leer el archivo como JSON: {error.msg} "
        f"(línea {error.lineno}, columna {error.colno})."
    )
