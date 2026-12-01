"""
Prueba el servidor MCP SIN agente y SIN modelo (banco P1–P8).
Se conecta por stdio, lista capacidades y llama a cada herramienta.

  python probar_servidor.py             -> solo lecturas (P1–P6). No modifica nada.
  python probar_servidor.py --escribir  -> agrega P7–P8: registra un pago real
                                           sobre el cargo de prueba ALQ-202611-PRUEBA-S05.
"""
import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVIDOR = str(Path(__file__).resolve().parent / "servidor_alquileres.py")
ESCRIBIR = "--escribir" in sys.argv

# Pago real de E2 (evidencia P2, pago_id 322): sirve para probar que la clave
# de idempotencia de S05 es la misma que la de n8n.
PAGO_E2 = {"cargo_id": "ALQ-202611-HAB-02", "unidad_id": "HAB-02", "concepto": "alquiler",
           "periodo": "2026-11", "monto_pagado": 80.0, "medio_pago": "yape",
           "referencia_pago": "P2-IDEMP-2026-001", "fecha_pago": "2026-11-09",
           "comprobante_url": "https://ejemplo.pe/c/p2-idemp-001"}

PAGO_PRUEBA = {"cargo_id": "ALQ-202611-PRUEBA-S05", "unidad_id": "PRUEBA-S05",
               "concepto": "alquiler", "periodo": "2026-11", "monto_pagado": 30.10,
               "medio_pago": "yape", "referencia_pago": "S05-P7-001",
               "fecha_pago": "2026-11-27"}

resultados = []


async def llamar(s, herramienta, args):
    r = await s.call_tool(herramienta, args)
    return json.loads(r.content[0].text)


def reportar(codigo, titulo, respuesta, pasa):
    resultados.append((codigo, titulo, pasa))
    print(f"\n[{codigo}] {titulo} -> {'PASA' if pasa else 'FALLA'}")
    print("   ", json.dumps(respuesta, ensure_ascii=False)[:400])


async def main():
    params = StdioServerParameters(command=sys.executable, args=[SERVIDOR])
    async with stdio_client(params) as (leer, escribir):
        async with ClientSession(leer, escribir) as s:
            await s.initialize()
            hs = await s.list_tools()
            print("HERRAMIENTAS:", [h.name for h in hs.tools])
            rs = await s.list_resources()
            print("RECURSOS:", [str(r.uri) for r in rs.resources])
            recurso = await s.read_resource("alquileres://reglas-pago")
            print("RECURSO (inicio):", recurso.contents[0].text.splitlines()[0])

            r = await llamar(s, "consultar_cargo", {"cargo_id": "ALQ-202609-DEP-101"})
            reportar("P1", "Consultar cargo existente", r, r["ok"] and r["cargo"]["cargo_id"] == "ALQ-202609-DEP-101")

            r = await llamar(s, "consultar_cargo", {"cargo_id": "ALQ-209901-DEP-999"})
            reportar("P2", "Consultar cargo inexistente", r, not r["ok"] and "que_hacer" in r)

            r = await llamar(s, "listar_cargos_pendientes", {"unidad_id": "DEP-101"})
            ok = r["ok"]
            r2 = await llamar(s, "listar_cargos_pendientes", {"unidad_id": "DEP-999"})
            reportar("P3", "Listar pendientes de DEP-101 (y unidad inexistente)",
                     {"DEP-101": r, "DEP-999": r2}, ok and not r2["ok"])

            r = await llamar(s, "buscar_pago", {"referencia_pago": "P2-IDEMP-2026-001"})
            reportar("P4", "Buscar pago existente (P2 de E2)", r, r["ok"] and r["cantidad"] >= 1)

            r = await llamar(s, "buscar_pago", {"referencia_pago": "NO-EXISTE-S05"})
            reportar("P5", "Buscar referencia inexistente", r, r["ok"] and r["cantidad"] == 0)

            invalido = {**PAGO_PRUEBA, "monto_pagado": 0, "medio_pago": "tarjeta",
                        "fecha_pago": "2099-01-01"}
            ra = await llamar(s, "preparar_registro_pago", invalido)
            rb = await llamar(s, "preparar_registro_pago", {
                **PAGO_PRUEBA, "cargo_id": "AGU-202611-DEP-101", "unidad_id": "DEP-101",
                "concepto": "agua", "monto_pagado": 999.0, "referencia_pago": "S05-P6-002"})
            rc = await llamar(s, "preparar_registro_pago", PAGO_E2)
            rd = await llamar(s, "confirmar_registro_pago", {"testigo": "TST-INVENTADO"})
            reportar("P6", "Registros inválidos: contrato / no corresponde / duplicado E2 / testigo falso",
                     {"contrato": ra, "no_corresponde": rb, "duplicado_E2": rc, "testigo_falso": rd},
                     not ra["ok"] and not rb["ok"] and rc.get("duplicado") is True and not rd["ok"])

            if ESCRIBIR:
                prep = await llamar(s, "preparar_registro_pago", PAGO_PRUEBA)
                if prep["ok"]:
                    conf = await llamar(s, "confirmar_registro_pago", {"testigo": prep["testigo"]})
                    reportar("P7", "Registro válido controlado (preparar + confirmar)",
                             {"preparar": prep, "confirmar": conf}, conf["ok"])
                    reuso = await llamar(s, "confirmar_registro_pago", {"testigo": prep["testigo"]})
                else:
                    reportar("P7", "Registro válido controlado (ya se había registrado antes)",
                             prep, prep.get("duplicado") is True)
                    reuso = {"ok": False, "nota": "testigo no emitido"}
                otra = await llamar(s, "preparar_registro_pago", PAGO_PRUEBA)
                reportar("P8", "Idempotencia: testigo reutilizado y mismo pago otra vez",
                         {"reusar_testigo": reuso, "preparar_de_nuevo": otra},
                         not reuso["ok"] and otra.get("duplicado") is True)
            else:
                print("\n(P7–P8 omitidas: ejecutar con --escribir para registrar el pago de prueba)")

    print("\nRESUMEN:", ", ".join(f"{c} {'✓' if p else '✗'}" for c, _, p in resultados))


asyncio.run(main())
