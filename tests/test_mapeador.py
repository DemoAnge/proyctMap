import json
import unittest
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

from mapeador.exportar import a_xlsx
from mapeador.lectura import leer_json
from mapeador.nucleo import ErrorMapeo, construir_tabla, detectar_objeto, inspeccionar, resolver_ruta

RAIZ = Path(__file__).resolve().parents[1]
EJEMPLO = json.loads((RAIZ / "ejemplos" / "respuesta_ok.json").read_text(encoding="utf-8"))


class PruebasCorte(unittest.TestCase):
    def test_objetos_anidados_quedan_al_lado(self):
        tabla = construir_tabla(EJEMPLO, {"ruta": "data.clientes"})
        self.assertEqual(tabla.total_filas, 2)
        self.assertEqual(tabla.modo_resuelto, "lista")
        self.assertEqual(
            tabla.columnas,
            [
                "id",
                "clienteId",
                "nombre",
                "dni",
                "activo",
                "direccion.ciudad",
                "direccion.distrito",
                "direccion.geo.lat",
                "direccion.geo.lng",
                "documento.tipo",
                "documento.numero",
                "etiquetas._cantidad",
                "etiquetas",
                "contactos._cantidad",
                "contactos[0].tipo",
                "contactos[0].valor",
                "contactos[1].tipo",
                "contactos[1].valor",
            ],
        )
        self.assertEqual(tabla.filas[0]["direccion.ciudad"], "Lima")
        self.assertEqual(tabla.filas[0]["direccion.geo.lat"], -12.12)
        self.assertEqual(tabla.filas[0]["etiquetas"], "vip | nuevo")
        self.assertEqual(tabla.filas[0]["contactos[0].tipo"], "email")
        self.assertEqual(tabla.filas[0]["contactos[1].tipo"], "tel")
        self.assertEqual(tabla.filas[0]["id"], "1001")
        self.assertNotEqual(tabla.filas[0]["id"], tabla.filas[1]["id"])
        self.assertEqual(tabla.filas[0]["clienteId"], "123456789012345678")
        self.assertEqual(tabla.filas[1]["clienteId"], "42")
        self.assertEqual(tabla.filas[0]["dni"], "00123456")

    def test_un_objeto_se_aplana_en_una_fila(self):
        datos = {
            "persona": {"nombre": "Ana", "edad": 30},
            "direccion": {"ciudad": "Lima", "geo": {"lat": 1}},
        }
        tabla = construir_tabla(datos, {"ruta": ""})
        self.assertEqual(tabla.total_filas, 1)
        self.assertEqual(tabla.modo_resuelto, "una_fila")
        self.assertEqual(tabla.filas[0]["persona.nombre"], "Ana")
        self.assertEqual(tabla.filas[0]["direccion.geo.lat"], 1)

    def test_mapa_de_registros(self):
        datos = {
            "10": {"nombre": "Ana", "edad": 3},
            "11": {"nombre": "Bo", "edad": 4},
        }
        tabla = construir_tabla(datos, {"ruta": ""})
        self.assertEqual(tabla.total_filas, 2)
        self.assertEqual(tabla.filas[0]["_clave"], "10")
        self.assertEqual(tabla.filas[1]["nombre"], "Bo")

    def test_lista_de_objetos_puede_quedar_en_texto(self):
        tabla = construir_tabla(
            EJEMPLO,
            {"ruta": "data.clientes", "listas_anidadas": "texto"},
        )
        self.assertNotIn("contactos[0].tipo", tabla.columnas)
        self.assertIn("email", tabla.filas[0]["contactos"])

    def test_ruta_con_clave_entre_comillas(self):
        self.assertEqual(
            resolver_ruta(EJEMPLO, 'data["clientes"][0].direccion.ciudad'),
            "Lima",
        )

    def test_ruta_inexistente(self):
        with self.assertRaises(ErrorMapeo):
            construir_tabla(EJEMPLO, {"ruta": "data.no_existe"})

    def test_generar_toma_el_objeto_despues_del_ok(self):
        productos = {
            "Respuesta": {"codigo": "000", "mensaje": "CONSULTA OK"},
            "Productos": [
                {
                    "IDProducto": "c5455329-e348-4a0a-a948-3e0aca1b2335",
                    "Servicio": "1008",
                    "Nombre": "AKIMOVIL PAQUETE",
                    "ValoresRecarga": [
                        {"Valor": "1.99", "Detalle": "2GB"},
                        {"Valor": "4.99", "Detalle": "5GB"},
                    ],
                }
            ],
        }
        self.assertEqual(detectar_objeto(productos)["ruta"], "Productos")
        info = inspeccionar(productos, {"detectar": True})
        self.assertTrue(info["ok"])
        self.assertEqual(info["perfil_aplicado"]["ruta"], "Productos")
        self.assertEqual(info["total_filas"], 1)
        self.assertEqual(info["columnas"][0], "IDProducto")
        self.assertIn("ValoresRecarga[0].Valor", info["columnas"])
        self.assertIn("ValoresRecarga[1].Detalle", info["columnas"])
        self.assertEqual(info["filas"][0][info["columnas"].index("IDProducto")], "c5455329-e348-4a0a-a948-3e0aca1b2335")
        self.assertEqual(detectar_objeto(EJEMPLO)["ruta"], "data.clientes")

    def test_ejemplo_incompleto_se_puede_leer(self):
        suelto = """
          "Respuesta": {
            "codigo": "000",
            "mensaje": "CONSULTA OK"
          },
        "Productos": [{
              "IDProducto": "c5455329-e348-4a0a-a948-3e0aca1b2335",
              "Nombre": "AKIMOVIL PAQUETE",
              "ValoresRecarga": [
                {"Valor": "1.99", "Detalle": "2GB ... navegacion"}
              ],
        },
        ….
        ]
        }
        """
        datos, avisos = leer_json(suelto)
        self.assertTrue(avisos)
        self.assertEqual(detectar_objeto(datos)["ruta"], "Productos")
        self.assertEqual(datos["Productos"][0]["ValoresRecarga"][0]["Detalle"], "2GB ... navegacion")
        self.assertEqual(datos["Respuesta"]["mensaje"], "CONSULTA OK")

    def test_sugerencia_principal_es_la_lista(self):
        info = inspeccionar(EJEMPLO, {"ruta": "data.clientes"})
        self.assertTrue(info["ok"])
        self.assertEqual(info["sugerencias"][0]["ruta"], "data.clientes")
        self.assertEqual(info["estado"][0]["ruta"], "ok")
        self.assertIs(info["estado"][0]["valor"], True)

    def test_excel_trae_datos_y_perfil(self):
        tabla = construir_tabla(EJEMPLO, {"ruta": "data.clientes"})
        libro = load_workbook(BytesIO(a_xlsx(tabla, "respuesta_ok.json")))
        self.assertEqual(libro.sheetnames, ["datos", "mapeo"])
        hoja = libro["datos"]
        self.assertEqual(hoja["A1"].value, "id")
        self.assertEqual(hoja["C2"].value, "Ana Ruiz")
        self.assertEqual(hoja.freeze_panes, "A2")
        mapeo = libro["mapeo"]
        self.assertEqual(mapeo["A3"].value, "archivo")
        self.assertEqual(mapeo["B4"].value, "data.clientes")

    def test_excel_no_ejecuta_formulas_ni_deja_controles(self):
        datos = [{"nota": "=1+1", "texto": "hola\x00mundo", "saldo": "-12.5"}]
        tabla = construir_tabla(datos, {"ruta": ""})
        libro = load_workbook(BytesIO(a_xlsx(tabla, "risco.json")))
        hoja = libro["datos"]
        self.assertEqual(hoja["A2"].value, "'=1+1")
        self.assertEqual(hoja["B2"].value, "holamundo")
        self.assertEqual(hoja["C2"].value, "-12.5")
        self.assertNotEqual(hoja["A2"].data_type, "f")


class PruebasHttp(unittest.TestCase):
    def setUp(self):
        from app import app

        self.cliente = app.test_client()

    def test_pagina_y_excel(self):
        pagina = self.cliente.get("/")
        self.assertEqual(pagina.status_code, 200)
        self.assertIn("Generar".encode(), pagina.data)

        respuesta = self.cliente.post(
            "/api/inspeccionar",
            json={"datos": EJEMPLO, "perfil": {"ruta": "data.clientes"}, "nombre": "respuesta_ok.json"},
        )
        cuerpo = respuesta.get_json()
        self.assertTrue(cuerpo["ok"])
        self.assertEqual(cuerpo["total_filas"], 2)

        excel = self.cliente.post(
            "/api/excel",
            json={"datos": EJEMPLO, "perfil": {"ruta": "data.clientes"}, "nombre": "respuesta_ok.json"},
        )
        self.assertEqual(excel.status_code, 200)
        self.assertTrue(excel.data.startswith(b"PK"))
        self.assertIn(b"attachment", excel.headers["Content-Disposition"].encode())

        formulario = self.cliente.post(
            "/api/inspeccionar",
            data={
                "texto": json.dumps(EJEMPLO),
                "nombre": "respuesta_ok.json",
                "perfil": json.dumps({"ruta": "data.clientes"}),
            },
        )
        self.assertEqual(formulario.status_code, 200)
        self.assertIn("direccion.geo.lat", formulario.get_json()["columnas"])
        ejemplo = self.cliente.get("/ejemplos/respuesta_ok.json")
        self.assertEqual(ejemplo.status_code, 200)
        self.assertIn(b"clientes", ejemplo.data)
        ejemplo.close()

        malo = self.cliente.post(
            "/api/inspeccionar",
            data={"texto": "{", "perfil": "{}"},
        )
        self.assertEqual(malo.status_code, 400)


if __name__ == "__main__":
    unittest.main()
