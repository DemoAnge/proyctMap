"""Escribe la tabla plana en un libro de Excel."""

from __future__ import annotations

import re
from datetime import datetime
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from mapeador.nucleo import Tabla

_ILEGAL = re.compile(r"[\000-\010\013\014\016-\037]")

_RELLENO = PatternFill("solid", fgColor="0E6B62")
_RELLENO_MAPA = PatternFill("solid", fgColor="8A5A12")
_FUENTE = Font(name="Calibri", bold=True, color="FFFFFF")
_TITULO = Font(name="Calibri", bold=True, size=14, color="1E1A16")
_ETIQUETA = Font(name="Calibri", bold=True, color="1E1A16")


def a_xlsx(tabla: Tabla, nombre_origen: str) -> bytes:
    libro = Workbook()
    extras: list[str] = []
    avisados: set[str] = set()
    _escribir_datos(libro.active, tabla, extras, avisados)
    if tabla.perfil.get("incluir_hoja_mapeo", True):
        hoja = _nombre_mapeo(tabla.perfil["hoja"])
        _escribir_mapeo(libro.create_sheet(hoja), tabla, nombre_origen, extras)
    buffer = BytesIO()
    libro.save(buffer)
    return buffer.getvalue()


def _escribir_datos(hoja, tabla: Tabla, extras: list[str], avisados: set[str]) -> None:
    hoja.title = tabla.perfil["hoja"]
    if not tabla.columnas:
        hoja["A1"] = "Esta ruta no produjo columnas."
        return

    hoja.append(tabla.columnas)
    for celda in hoja[1]:
        celda.font = _FUENTE
        celda.fill = _RELLENO
        celda.alignment = Alignment(vertical="center")
    hoja.row_dimensions[1].height = 22
    hoja.freeze_panes = "A2"
    hoja.auto_filter.ref = f"A1:{get_column_letter(len(tabla.columnas))}{max(tabla.total_filas + 1, 1)}"

    for fila in tabla.filas:
        hoja.append([
            _valor_excel(fila.get(columna), extras, avisados)
            for columna in tabla.columnas
        ])

    for indice, columna in enumerate(tabla.columnas, start=1):
        ancho = len(columna)
        for fila in tabla.filas[:25]:
            valor = fila.get(columna)
            if valor is not None:
                ancho = max(ancho, min(len(str(valor)), 40))
        hoja.column_dimensions[get_column_letter(indice)].width = min(max(ancho + 2, 12), 42)


def _escribir_mapeo(hoja, tabla: Tabla, nombre_origen: str, extras: list[str]) -> None:
    hoja["A1"] = "Parametros de este corte"
    hoja["A1"].font = _TITULO
    hoja.merge_cells("A1:B1")
    perfil = tabla.perfil
    advertencias = list(tabla.advertencias) + list(extras)
    pares = [
        ("archivo", nombre_origen),
        ("ruta", perfil["ruta"] or "(raíz)"),
        ("modo_objeto", perfil["modo_objeto"]),
        ("modo_resuelto", tabla.modo_resuelto),
        ("listas_anidadas", perfil["listas_anidadas"]),
        ("separador_columnas", perfil["separador_columnas"]),
        ("separador_listas", perfil["separador_listas"]),
        ("max_elementos_lista", perfil["max_elementos_lista"]),
        ("identificadores_como_texto", perfil["identificadores_como_texto"]),
        ("filas", tabla.total_filas),
        ("columnas", tabla.total_columnas),
        ("generado", datetime.now().isoformat(timespec="seconds")),
        ("advertencias", " | ".join(advertencias) if advertencias else ""),
    ]
    for indice, (clave, valor) in enumerate(pares, start=3):
        hoja.cell(indice, 1, clave).font = _ETIQUETA
        hoja.cell(indice, 2, valor)

    inicio = len(pares) + 5
    hoja.cell(inicio, 1, "columna").font = _FUENTE
    hoja.cell(inicio, 2, "vacios").font = _FUENTE
    hoja.cell(inicio, 3, "con_dato").font = _FUENTE
    hoja.cell(inicio, 4, "ejemplo").font = _FUENTE
    for celda in hoja[inicio]:
        if celda.value:
            celda.fill = _RELLENO_MAPA
            celda.font = _FUENTE

    for desplazamiento, columna in enumerate(tabla.columnas, start=1):
        vacios = 0
        ejemplo = ""
        for fila in tabla.filas:
            valor = fila.get(columna)
            if valor is None or valor == "":
                vacios += 1
            elif ejemplo == "":
                ejemplo = valor
        hoja.cell(inicio + desplazamiento, 1, columna)
        hoja.cell(inicio + desplazamiento, 2, vacios)
        hoja.cell(inicio + desplazamiento, 3, tabla.total_filas - vacios)
        hoja.cell(inicio + desplazamiento, 4, _valor_excel(ejemplo, [], set()) if ejemplo != "" else None)

    hoja.column_dimensions["A"].width = 36
    hoja.column_dimensions["B"].width = 28
    hoja.column_dimensions["C"].width = 14
    hoja.column_dimensions["D"].width = 42
    hoja.freeze_panes = "A2"


def _valor_excel(valor, extras: list[str], avisados: set[str]):
    if valor is None:
        return None
    if isinstance(valor, str):
        limpio = _ILEGAL.sub("", valor)
        if len(limpio) > 32767:
            if "recorte" not in avisados:
                avisados.add("recorte")
                extras.append("Algún texto superaba el límite de una celda de Excel y se recortó.")
            limpio = limpio[:32766] + "…"
        if _parece_formula(limpio):
            limpio = "'" + limpio
        return limpio
    return valor


def _parece_formula(texto: str) -> bool:
    if not texto:
        return False
    if texto[0] in "=@\t\r":
        return True
    if texto[0] not in "+-":
        return False
    try:
        float(texto)
    except ValueError:
        return True
    return False


def _nombre_mapeo(hoja_datos: str) -> str:
    if hoja_datos.casefold() == "mapeo":
        return "parametros"
    return "mapeo"
