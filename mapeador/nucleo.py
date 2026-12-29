"""Convierte un nodo JSON en una tabla plana.

Cada objeto anidado se abre en columnas de la misma fila (persona.nombre,
direccion.ciudad). Una lista de objetos también sigue en esa fila, hacia
el lado: ValoresRecarga[0].Valor, ValoresRecarga[1].Valor.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

DATA_KEYS = {
    "data",
    "datos",
    "result",
    "resultado",
    "results",
    "payload",
    "response",
    "respuesta",
    "body",
    "items",
    "records",
    "registros",
    "lista",
    "rows",
    "content",
    "value",
    "values",
    "detalle",
    "detalles",
    "listaresultados",
    "resultados",
}

OK_KEYS = {
    "ok",
    "success",
    "exito",
    "éxito",
    "status",
    "estado",
}

CAMPOS_ESTADO = OK_KEYS | {"codigo", "code", "mensaje", "message", "msg"}

ID_EXACT = {
    "id",
    "dni",
    "ruc",
    "cuit",
    "rfc",
    "codigo",
    "clave",
    "telefono",
    "teléfono",
    "celular",
    "documento",
    "nro",
    "numero",
    "número",
    "uuid",
    "guid",
}


class ErrorMapeo(ValueError):
    """El JSON o el perfil no se pueden mapear."""


@dataclass
class Tabla:
    columnas: list[str]
    filas: list[dict]
    advertencias: list[str]
    ruta: str
    modo_resuelto: str
    perfil: dict

    @property
    def total_filas(self) -> int:
        return len(self.filas)

    @property
    def total_columnas(self) -> int:
        return len(self.columnas)


@dataclass
class _Ctx:
    sep: str
    sep_listas: str
    listas: str
    max_items: int
    ident_texto: bool
    advertencias: list[str] = field(default_factory=list)
    _avisos: set[str] = field(default_factory=set)

    def avisar(self, mensaje: str) -> None:
        if mensaje in self._avisos:
            return
        self._avisos.add(mensaje)
        if len(self.advertencias) < 12:
            self.advertencias.append(mensaje)


def perfil_normalizado(raw: dict | None) -> dict:
    raw = raw or {}
    modo = raw.get("modo_objeto") or "auto"
    if modo not in ("auto", "una_fila", "fila_por_clave"):
        raise ErrorMapeo("El modo del objeto debe ser auto, una_fila o fila_por_clave.")

    listas = raw.get("listas_anidadas") or "filas"
    if listas == "columnas":
        listas = "filas"
    if listas not in ("filas", "texto"):
        raise ErrorMapeo("Las listas anidadas deben ir en filas o en texto.")

    try:
        max_el = int(raw.get("max_elementos_lista") if raw.get("max_elementos_lista") not in (None, "") else 25)
    except (TypeError, ValueError) as exc:
        raise ErrorMapeo("El máximo de elementos por lista debe ser un número.") from exc
    if max_el < 1 or max_el > 100:
        raise ErrorMapeo("El máximo de elementos por lista va de 1 a 100.")

    sep = raw.get("separador_columnas")
    sep = "." if sep is None or sep == "" else str(sep)
    if len(sep) > 3:
        raise ErrorMapeo("El separador de columnas admite hasta 3 caracteres.")

    if "separador_listas" in raw and raw.get("separador_listas") is not None:
        sep_listas = str(raw.get("separador_listas"))
    else:
        sep_listas = " | "
    if len(sep_listas) > 12:
        raise ErrorMapeo("El separador de listas admite hasta 12 caracteres.")

    hoja = _sanear_hoja(str(raw.get("hoja") or "datos"))
    ruta = str(raw.get("ruta") or "").strip()
    if len(ruta) > 500:
        raise ErrorMapeo("La ruta es demasiado larga.")

    ident = raw.get("identificadores_como_texto")
    mapeo = raw.get("incluir_hoja_mapeo")
    detectar = bool(raw.get("detectar"))
    try:
        preview = int(raw.get("filas_preview") or 40)
    except (TypeError, ValueError) as exc:
        raise ErrorMapeo("Las filas de vista previa deben ser un número.") from exc
    preview = min(max(preview, 1), 200)

    return {
        "ruta": ruta,
        "modo_objeto": modo,
        "listas_anidadas": listas,
        "separador_columnas": sep,
        "separador_listas": sep_listas,
        "max_elementos_lista": max_el,
        "hoja": hoja,
        "incluir_hoja_mapeo": True if mapeo is None else bool(mapeo),
        "identificadores_como_texto": True if ident is None else bool(ident),
        "filas_preview": preview,
        "detectar": detectar,
    }


def construir_tabla(datos, perfil: dict | None = None) -> Tabla:
    cfg = perfil_normalizado(perfil)
    nodo = resolver_ruta(datos, cfg["ruta"])
    modo = _resolver_modo(nodo, cfg["modo_objeto"])
    ctx = _Ctx(
        sep=cfg["separador_columnas"],
        sep_listas=cfg["separador_listas"],
        listas=cfg["listas_anidadas"],
        max_items=cfg["max_elementos_lista"],
        ident_texto=cfg["identificadores_como_texto"],
    )
    registros = list(_registros(nodo, modo))
    if isinstance(nodo, list) and len(nodo) == 0:
        ctx.avisar("La ruta apunta a una lista vacía.")

    orden: list[str] = []
    vistos: set[str] = set()
    filas: list[dict] = []
    for clave, valor in registros:
        for plano in _expandir_registro(clave, valor, ctx):
            for columna in plano:
                if columna not in vistos:
                    vistos.add(columna)
                    orden.append(columna)
            filas.append(plano)

    if not orden and filas:
        ctx.avisar("El objeto no tiene campos. La fila quedó vacía.")
    if len(orden) > 300:
        ctx.avisar(
            f"Salieron {len(orden)} columnas. Si es demasiado ancho, baja el máximo "
            "de elementos o pasa las listas anidadas a texto."
        )
    return Tabla(
        columnas=orden,
        filas=filas,
        advertencias=list(ctx.advertencias),
        ruta=cfg["ruta"],
        modo_resuelto=modo,
        perfil=cfg,
    )


def inspeccionar(datos, perfil: dict | None = None) -> dict:
    cfg = perfil_normalizado(perfil)
    deteccion = None
    if cfg.get("detectar"):
        deteccion = detectar_objeto(datos)
        cfg = dict(cfg)
        cfg["ruta"] = deteccion["ruta"]
        cfg["detectar"] = False
    sugerencias = sugerir(datos)
    estado = _estado_respuesta(datos)
    arbol = _arbol(datos, "raíz", "", "", 0, False)
    try:
        tabla = construir_tabla(datos, cfg)
    except ErrorMapeo as exc:
        return {
            "ok": False,
            "error": str(exc),
            "sugerencias": sugerencias,
            "estado": estado,
            "arbol": arbol,
            "perfil_aplicado": cfg,
            "deteccion": deteccion,
        }

    limite = cfg["filas_preview"]
    preview = []
    for fila in tabla.filas[:limite]:
        preview.append([_recortar(fila.get(col)) for col in tabla.columnas])

    return {
        "ok": True,
        "sugerencias": sugerencias,
        "estado": estado,
        "arbol": arbol,
        "perfil_aplicado": cfg,
        "modo_resuelto": tabla.modo_resuelto,
        "columnas": tabla.columnas,
        "filas": preview,
        "total_filas": tabla.total_filas,
        "total_columnas": tabla.total_columnas,
        "preview_filas": min(limite, tabla.total_filas),
        "advertencias": tabla.advertencias,
        "deteccion": deteccion,
    }


def detectar_objeto(datos) -> dict:
    """Elige el objeto de datos que viene después de la marca OK."""
    if isinstance(datos, list):
        return {
            "ruta": "",
            "motivo": "El archivo ya es una lista. Cada elemento queda en una fila.",
            "encontrado": True,
        }
    if not isinstance(datos, dict):
        return {
            "ruta": "",
            "motivo": "El archivo es un valor suelto.",
            "encontrado": False,
        }

    candidatos = []

    def visitar(nodo, ruta: str, profundidad: int) -> None:
        if profundidad > 8 or not isinstance(nodo, dict):
            return
        hallado = _datos_despues_de_ok(nodo, ruta)
        if hallado:
            hallado["profundidad"] = profundidad
            candidatos.append(hallado)
        for clave, valor in nodo.items():
            if isinstance(valor, dict):
                visitar(valor, _unir(ruta, str(clave)), profundidad + 1)

    visitar(datos, "", 0)
    if candidatos:
        candidatos.sort(key=lambda item: (not item["despues"], item["profundidad"], -item["puntaje"]))
        mejor = candidatos[0]
        return {"ruta": mejor["ruta"], "motivo": mejor["motivo"], "encontrado": True}

    sugerencias = sugerir(datos)
    if sugerencias:
        return {
            "ruta": sugerencias[0]["ruta"],
            "motivo": "No apareció un OK. Se usó " + sugerencias[0]["etiqueta"] + ".",
            "encontrado": True,
        }
    return {
        "ruta": "",
        "motivo": "No hubo un objeto de datos reconocible. Se usa el archivo completo.",
        "encontrado": False,
    }


def _datos_despues_de_ok(nodo: dict, ruta: str):
    claves = list(nodo.keys())
    marcas = [indice for indice, clave in enumerate(claves) if _es_marca_ok(clave, nodo[clave])]
    if not marcas:
        return None
    ultima = marcas[-1]
    for despues, grupo in ((True, claves[ultima + 1 :]), (False, claves[:ultima])):
        mejor = None
        for clave in grupo:
            valor = nodo[clave]
            puntaje = _puntaje_dato(valor)
            if puntaje <= 0:
                continue
            if mejor is None or puntaje > mejor[0]:
                mejor = (puntaje, clave, valor)
        if not mejor:
            continue
        puntaje, clave, valor = mejor
        destino = _unir(ruta, str(clave))
        if isinstance(valor, dict) and _es_envoltorio(valor):
            lista = _mejor_lista(valor, destino)
            if lista:
                destino = lista[0]
        return {
            "ruta": destino,
            "puntaje": puntaje,
            "despues": despues,
            "motivo": "Después del OK se tomó " + (destino or "la raíz") + ".",
        }
    return None


def _es_marca_ok(clave, valor) -> bool:
    if isinstance(valor, dict):
        return _es_bloque_estado(valor)
    return _campo_estado_ok(clave, valor)


def _campo_estado_ok(clave, valor) -> bool:
    nombre = str(clave).casefold()
    if nombre not in CAMPOS_ESTADO:
        return False
    return _valor_ok(valor)


def _valor_ok(valor) -> bool:
    if valor is True:
        return True
    if isinstance(valor, str):
        texto = " ".join(valor.strip().casefold().split())
        if texto in {
            "ok",
            "true",
            "success",
            "exitoso",
            "exito",
            "éxito",
            "000",
            "00",
            "0",
            "200",
            "consulta ok",
        }:
            return True
        return texto.endswith(" ok")
    if isinstance(valor, (int, float)) and not isinstance(valor, bool) and valor in (0, 200):
        return True
    return False


def _es_bloque_estado(nodo) -> bool:
    if not isinstance(nodo, dict) or not nodo:
        return False
    if any(isinstance(valor, (dict, list)) for valor in nodo.values()):
        return False
    return any(_campo_estado_ok(clave, valor) for clave, valor in nodo.items())


def _puntaje_dato(valor) -> int:
    if isinstance(valor, list):
        if valor and all(isinstance(item, dict) for item in valor[:8]):
            return 200 + min(len(valor), 500)
        if valor:
            return 30
        return 0
    if isinstance(valor, dict):
        if _es_bloque_estado(valor):
            return 0
        if _es_mapa_de_registros(valor):
            return 180 + min(len(valor), 200)
        if any(isinstance(interno, (dict, list)) for interno in valor.values()):
            return 70
    return 0


def _es_envoltorio(nodo: dict) -> bool:
    if _es_bloque_estado(nodo) or _es_mapa_de_registros(nodo):
        return False
    listas = [
        valor
        for valor in nodo.values()
        if isinstance(valor, list) and valor and all(isinstance(item, dict) for item in valor[:8])
    ]
    if not listas:
        return any(isinstance(valor, dict) and not _es_bloque_estado(valor) for valor in nodo.values())
    propios = sum(1 for valor in nodo.values() if not isinstance(valor, list))
    return propios <= 6


def _mejor_lista(nodo, ruta: str, profundidad: int = 0):
    if isinstance(nodo, list):
        if nodo and all(isinstance(item, dict) for item in nodo[:8]):
            return ruta, len(nodo)
        return None
    if not isinstance(nodo, dict) or profundidad > 4 or _es_mapa_de_registros(nodo):
        return None
    mejor = None
    for clave, valor in nodo.items():
        if isinstance(valor, dict) and _es_bloque_estado(valor):
            continue
        hallado = _mejor_lista(valor, _unir(ruta, str(clave)), profundidad + 1)
        if hallado and (mejor is None or hallado[1] > mejor[1]):
            mejor = hallado
    return mejor


def sugerir(datos) -> list[dict]:
    hallados: list[dict] = []

    def visitar(nodo, ruta: str, clave: str, cerca_ok: bool, profundidad: int) -> None:
        if profundidad > 8:
            return
        if isinstance(nodo, dict):
            propio_ok = _tiene_marca_ok(nodo)
            siguiente = cerca_ok or propio_ok
            es_mapa = _es_mapa_de_registros(nodo)
            item = _puntuar(nodo, ruta, clave, siguiente, es_mapa)
            if item and not (ruta == "" and not es_mapa):
                hallados.append(item)
            for k, valor in nodo.items():
                if profundidad == 8:
                    continue
                visitar(valor, _unir(ruta, k), str(k), siguiente, profundidad + 1)
            return
        if isinstance(nodo, list):
            item = _puntuar(nodo, ruta, clave, cerca_ok, False)
            if item:
                hallados.append(item)
            return

    visitar(datos, "", "", False, 0)
    hallados.sort(key=lambda item: item["puntaje"], reverse=True)
    return hallados[:8]


def resolver_ruta(datos, ruta: str):
    tokens = _tokenizar(ruta)
    actual = datos
    recorrido = ""
    for token in tokens:
        if isinstance(token, int):
            if not isinstance(actual, list):
                raise ErrorMapeo(f"«{recorrido or 'raíz'}» no es una lista y no admite [{token}].")
            if token < 0 or token >= len(actual):
                raise ErrorMapeo(
                    f"El índice [{token}] no existe en «{recorrido or 'raíz'}» (tiene {len(actual)})."
                )
            actual = actual[token]
            recorrido = f"{recorrido}[{token}]"
            continue
        if not isinstance(actual, dict):
            raise ErrorMapeo(f"«{recorrido or 'raíz'}» no es un objeto y no tiene la clave «{token}».")
        if token not in actual:
            muestra = ", ".join(str(k) for k in list(actual)[:12]) or "(sin claves)"
            donde = recorrido or "la raíz"
            raise ErrorMapeo(f"No existe «{token}» en {donde}. Claves: {muestra}")
        actual = actual[token]
        recorrido = _unir(recorrido, token)
    return actual


def _registros(nodo, modo: str):
    if isinstance(nodo, list):
        for item in nodo:
            yield None, item
        return
    if isinstance(nodo, dict) and modo == "fila_por_clave":
        for clave, valor in nodo.items():
            yield str(clave), valor
        return
    yield None, nodo


def _resolver_modo(nodo, pedido: str) -> str:
    if isinstance(nodo, list):
        return "lista"
    if not isinstance(nodo, dict):
        return "valor"
    if pedido == "una_fila":
        return "una_fila"
    if pedido == "fila_por_clave":
        return "fila_por_clave"
    if _es_mapa_de_registros(nodo):
        return "fila_por_clave"
    return "una_fila"


def _es_mapa_de_registros(nodo: dict) -> bool:
    if len(nodo) < 2:
        return False
    valores = list(nodo.values())
    if not all(isinstance(valor, dict) for valor in valores):
        return False
    conjuntos = [set(valor.keys()) for valor in valores]
    if not any(conjuntos):
        return True
    puntajes = []
    for indice, base in enumerate(conjuntos):
        for otro in conjuntos[indice + 1 :]:
            union = base | otro
            if not union:
                continue
            puntajes.append(len(base & otro) / len(union))
    if not puntajes:
        return True
    return (sum(puntajes) / len(puntajes)) >= 0.5


def _expandir_registro(clave, valor, ctx: _Ctx) -> list[dict]:
    if isinstance(valor, dict):
        filas = _filas_de_dict(valor, ctx)
    elif isinstance(valor, list):
        filas = [_filas_de_campo(valor, "valor", ctx)]
    else:
        filas = [{"valor": _escalar("valor", valor, ctx)}]
    if clave is None:
        return filas
    salida = []
    for fila in filas:
        nueva = {}
        if "_clave" in fila:
            nueva["clave_origen"] = clave
        else:
            nueva["_clave"] = clave
        nueva.update(fila)
        salida.append(nueva)
    return salida


def _filas_de_dict(nodo: dict, ctx: _Ctx) -> list[dict]:
    fila: dict = {}
    for clave, valor in nodo.items():
        fila.update(_filas_de_campo(valor, str(clave), ctx))
    return [fila]


def _filas_de_campo(valor, prefijo: str, ctx: _Ctx) -> dict:
    if isinstance(valor, dict):
        if not valor:
            return {prefijo: None} if prefijo else {}
        salida: dict = {}
        for clave, interno in _filas_de_dict(valor, ctx)[0].items():
            salida[f"{prefijo}{ctx.sep}{clave}" if prefijo else clave] = interno
        return salida
    salida = {}
    _volcar(valor, prefijo, ctx, salida)
    return salida


def _volcar(valor, prefijo: str, ctx: _Ctx, salida: dict) -> None:
    if isinstance(valor, dict):
        if not valor:
            salida[prefijo] = None
            return
        for clave, interno in valor.items():
            _volcar(interno, _unir(prefijo, str(clave), ctx.sep), ctx, salida)
        return

    if isinstance(valor, list):
        salida[f"{prefijo}{ctx.sep}_cantidad"] = len(valor)
        if not valor:
            salida[prefijo] = None
            return
        if all(not isinstance(item, (dict, list)) for item in valor):
            salida[prefijo] = _unir_escalares(valor, ctx.sep_listas)
            return
        if ctx.listas == "texto":
            salida[prefijo] = _texto_json(valor, ctx, prefijo)
            return
        visibles = valor[: ctx.max_items]
        if len(valor) > ctx.max_items:
            ctx.avisar(
                f"«{prefijo}» supera el máximo de {ctx.max_items} elementos. "
                "El resto no cabe en la misma fila."
            )
        for indice, item in enumerate(visibles):
            _volcar(item, f"{prefijo}[{indice}]", ctx, salida)
        return

    salida[prefijo] = _escalar(prefijo, valor, ctx)


def _escalar(ruta: str, valor, ctx: _Ctx):
    if isinstance(valor, str):
        return valor
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, int) and not isinstance(valor, bool):
        hoja = _hoja_de_ruta(ruta, ctx.sep)
        if abs(valor) >= 10**15 or (ctx.ident_texto and _es_identificador(hoja)):
            return str(valor)
        return valor
    if isinstance(valor, float):
        return valor
    if valor is None:
        return None
    return str(valor)


def _es_identificador(hoja: str) -> bool:
    if hoja.casefold() in ID_EXACT:
        return True
    if hoja.endswith("_id") or hoja.endswith("Id"):
        return True
    if hoja.endswith("_codigo") or hoja.endswith("Codigo"):
        return True
    return False


def _hoja_de_ruta(ruta: str, sep: str) -> str:
    limpio = re.sub(r"\[\d+\]", "", ruta)
    if sep and sep != ".":
        limpio = limpio.replace(sep, ".")
    partes = [parte for parte in re.split(r"[.\[]", limpio) if parte]
    return partes[-1].rstrip("]") if partes else ruta


def _texto_json(valor, ctx: _Ctx, prefijo: str) -> str:
    texto = json.dumps(valor, ensure_ascii=False, separators=(",", ":"))
    if len(texto) > 32000:
        ctx.avisar(f"«{prefijo}» se recortó porque no cabe en una celda de Excel.")
        return texto[:32000] + "…"
    return texto


def _tokenizar(ruta: str) -> list:
    ruta = ruta.strip()
    if ruta in ("", "$", ".", "/"):
        return []
    if ruta.startswith("$."):
        ruta = ruta[2:]
    elif ruta.startswith("$"):
        ruta = ruta[1:]
    tokens = []
    i = 0
    n = len(ruta)
    while i < n:
        if ruta[i] == ".":
            i += 1
            if i >= n:
                raise ErrorMapeo("La ruta termina en un punto.")
            continue
        if ruta[i] == "[":
            fin = ruta.find("]", i)
            if fin < 0:
                raise ErrorMapeo("Falta el cierre ] en la ruta.")
            interno = ruta[i + 1 : fin].strip()
            if interno.isdigit():
                tokens.append(int(interno))
            elif len(interno) >= 2 and interno[0] == interno[-1] and interno[0] in "\"'":
                tokens.append(interno[1:-1])
            elif interno:
                tokens.append(interno)
            else:
                raise ErrorMapeo("Hay un corchete vacío en la ruta.")
            i = fin + 1
            continue
        j = i
        while j < n and ruta[j] not in ".[":
            j += 1
        if j == i:
            raise ErrorMapeo(f"No pude leer la ruta en «{ruta[i:]}».")
        tokens.append(ruta[i:j])
        i = j
    return tokens


def _unir(base: str, clave: str, sep: str = ".") -> str:
    if re.fullmatch(r"[A-Za-z_][\w]*", clave):
        return f"{base}{sep}{clave}" if base else clave
    escapada = clave.replace('"', '\\"')
    if base:
        return f'{base}["{escapada}"]'
    return f'["{escapada}"]'


def _puntuar(nodo, ruta: str, clave: str, cerca_ok: bool, es_mapa: bool):
    motivos = []
    puntaje = 0
    tipo = ""
    if isinstance(nodo, list):
        if not nodo:
            return None
        muestra = nodo[:8]
        if all(isinstance(item, dict) for item in muestra):
            puntaje = 120 + min(len(nodo), 40)
            tipo = "lista"
            motivos.append(f"Lista de {len(nodo)} objetos")
        else:
            puntaje = 28
            tipo = "lista"
            motivos.append(f"Lista de {len(nodo)} valores")
    elif isinstance(nodo, dict) and es_mapa:
        puntaje = 110 + min(len(nodo), 40)
        tipo = "mapa"
        motivos.append(f"Mapa de {len(nodo)} registros con la misma forma")
    elif isinstance(nodo, dict) and any(isinstance(valor, (dict, list)) for valor in nodo.values()):
        puntaje = 46
        tipo = "objeto"
        motivos.append(f"Objeto con {len(nodo)} claves")
    else:
        return None

    if cerca_ok:
        puntaje += 35
        motivos.append("dentro de la respuesta")
    if clave.casefold() in DATA_KEYS:
        puntaje += 25
        motivos.append("nombre típico de datos")
    return {
        "ruta": ruta,
        "etiqueta": ruta or "(raíz)",
        "tipo": tipo,
        "motivo": "; ".join(motivos),
        "puntaje": puntaje,
    }


def _tiene_marca_ok(nodo: dict) -> bool:
    for clave, valor in nodo.items():
        if str(clave).casefold() not in OK_KEYS:
            continue
        if isinstance(valor, bool):
            return True
        if isinstance(valor, (int, float)) and not isinstance(valor, bool):
            return True
        if isinstance(valor, str) and valor.strip():
            return True
    return False


def _estado_respuesta(datos) -> list[dict]:
    encontrados = []

    def visitar(nodo, ruta: str, profundidad: int) -> None:
        if profundidad > 3 or not isinstance(nodo, dict):
            return
        for clave, valor in nodo.items():
            actual = _unir(ruta, str(clave))
            if str(clave).casefold() in CAMPOS_ESTADO and not isinstance(valor, (dict, list)):
                encontrados.append({"ruta": actual, "valor": _recortar(valor, 80)})
            elif isinstance(valor, dict):
                visitar(valor, actual, profundidad + 1)

    if isinstance(datos, dict):
        visitar(datos, "", 0)
    return encontrados[:6]


def _arbol(nodo, nombre: str, ruta: str, extract: str, depth: int, dentro_lista: bool) -> dict:
    nodo_ui = {
        "nombre": nombre,
        "tipo": _tipo(nodo),
        "ruta": ruta,
        "ruta_extraccion": extract,
        "detalle": _detalle(nodo),
        "dentro_de_lista": dentro_lista,
        "hijos": [],
    }
    if depth >= 7:
        return nodo_ui
    if isinstance(nodo, dict):
        claves = list(nodo)[:25]
        for clave in claves:
            siguiente = _unir(ruta, str(clave))
            destino = extract if dentro_lista else siguiente
            nodo_ui["hijos"].append(
                _arbol(nodo[clave], str(clave), siguiente, destino, depth + 1, dentro_lista)
            )
        if len(nodo) > 25:
            nodo_ui["hijos"].append(
                {
                    "nombre": f"… y {len(nodo) - 25} claves más",
                    "tipo": "aviso",
                    "ruta": "",
                    "ruta_extraccion": "",
                    "detalle": "",
                    "dentro_de_lista": False,
                    "hijos": [],
                }
            )
    elif isinstance(nodo, list) and nodo:
        nodo_ui["hijos"].append(
            _arbol(nodo[0], "[cada elemento]", f"{ruta}[0]", ruta, depth + 1, True)
        )
    return nodo_ui


def _tipo(valor) -> str:
    if valor is None:
        return "nulo"
    if isinstance(valor, bool):
        return "bool"
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        return "numero"
    if isinstance(valor, str):
        return "texto"
    if isinstance(valor, list):
        return "lista"
    if isinstance(valor, dict):
        return "objeto"
    return "otro"


def _detalle(valor) -> str:
    if valor is None:
        return "nulo"
    if isinstance(valor, bool):
        return "true" if valor else "false"
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        return str(valor)
    if isinstance(valor, str):
        return _recortar(valor, 60)
    if isinstance(valor, list):
        if not valor:
            return "0 elementos"
        return f"{len(valor)} elementos · {_tipo(valor[0])}"
    if isinstance(valor, dict):
        return f"{len(valor)} claves"
    return _tipo(valor)


def _recortar(valor, limite: int = 300):
    if isinstance(valor, str) and len(valor) > limite:
        return valor[:limite] + "…"
    return valor


def _sanear_hoja(nombre: str) -> str:
    limpio = "".join(caracter for caracter in nombre if caracter not in "[]:*?/\\")
    limpio = limpio.strip().strip("'")
    return (limpio or "datos")[:31]


def _unir_escalares(valores, separador: str) -> str:
    partes = []
    for valor in valores:
        if valor is None:
            partes.append("")
        elif valor is True:
            partes.append("true")
        elif valor is False:
            partes.append("false")
        else:
            partes.append(str(valor))
    return separador.join(partes)
