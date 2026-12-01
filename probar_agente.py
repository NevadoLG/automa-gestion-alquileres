"""
Verifica el cableado del agente y sus guardas con un MODELO SIMULADO (sin clave del modelo).
Usa el servidor MCP real, por lo que sí necesita SUPABASE_KEY en .env.

  python probar_agente.py             -> G1–G4, sin escribir en la base
  python probar_agente.py --escribir  -> agrega G5: registro aprobado de S/ 1.00 en el cargo de prueba

G1  Ciclo Human → AI → Tool → AI (consulta de deuda)
G2  Aprobación humana: preparar → confirmar → la persona RECHAZA → no se registra
G3  Guarda de iteraciones: el modelo entra en bucle → se corta y se escala
G4  Testigo inventado: aunque se apruebe, el servidor lo rechaza
G5  (--escribir) Registro aprobado: preparar → confirmar → la persona APRUEBA
"""
import asyncio
import json
import sys
import time
import uuid

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_mcp_adapters.client import MultiServerMCPClient

import agente_alquileres as ag

PRUEBA = {"cargo_id": "ALQ-202611-PRUEBA-S05", "unidad_id": "PRUEBA-S05", "concepto": "alquiler",
          "periodo": "2026-11", "monto_pagado": 1.00, "medio_pago": "yape",
          "fecha_pago": "2026-11-28"}


def pedir(nombre, args):
    return AIMessage(content="", tool_calls=[{"name": nombre, "args": args, "id": f"llamada_{uuid.uuid4().hex[:6]}"}])


def testigo_de(mensajes):
    for m in reversed(mensajes):
        if isinstance(m, ToolMessage) and m.name == "preparar_registro_pago":
            return (ag.contenido_json(m) or {}).get("testigo", "SIN-TESTIGO")
    return "SIN-TESTIGO"


class ModeloSimulado(BaseChatModel):
    """Sigue un guion: cada paso es un AIMessage o una función (mensajes) -> AIMessage."""
    guion: list = []
    bucle: bool = False   # repite el primer paso para siempre (G3)
    paso: int = 0

    @property
    def _llm_type(self):
        return "simulado"

    def bind_tools(self, tools, **kw):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        if self.bucle:
            msg = self.guion[0]
        else:
            msg = self.guion[min(self.paso, len(self.guion) - 1)]
            self.paso += 1
        if callable(msg):
            msg = msg(messages)
        # Copia con identificadores nuevos: cada respuesta del modelo es un mensaje distinto
        msg = AIMessage(content=msg.content, tool_calls=[
            {**tc, "id": f"llamada_{uuid.uuid4().hex[:6]}"} for tc in msg.tool_calls])
        return ChatResult(generations=[ChatGeneration(message=msg)])


resultados = []


def reportar(codigo, titulo, r, pasa, aprobaciones=None):
    resultados.append((codigo, pasa))
    ciclo = " -> ".join(type(m).__name__ for m in r["mensajes"])
    print(f"\n[{codigo}] {titulo} -> {'PASA' if pasa else 'FALLA'}")
    print("    ciclo:", ciclo)
    ag.mostrar_traza(r["mensajes"])
    if aprobaciones is not None:
        print("    aprobación solicitada a la persona:", aprobaciones)
    print("    respuesta:", ag.texto_respuesta(r["respuesta"])[:160].replace("\n", " "))


async def correr(herramientas, guion, consulta, aprobar=None, bucle=False):
    agente = ag.crear_agente(ModeloSimulado(guion=guion, bucle=bucle), herramientas)
    pedidas = []

    def decidir(accion, resumen):
        pedidas.append({"testigo": accion["args"].get("testigo"),
                        "monto": (resumen or {}).get("monto_pagado")})
        return aprobar

    r = await ag.atender(agente, consulta, str(uuid.uuid4()), aprobar=decidir)
    return r, pedidas


def resultado(r, herramienta):
    for m in r["mensajes"]:
        if isinstance(m, ToolMessage) and m.name == herramienta:
            return ag.contenido_json(m) or {}
    return {}


async def main():
    cliente = MultiServerMCPClient(ag.SERVIDORES)
    herramientas = await ag.cargar_herramientas(cliente)

    # G1 · ciclo básico
    r, _ = await correr(herramientas, [pedir("listar_cargos_pendientes", {"unidad_id": "DEP-101"}),
                                       AIMessage(content="El DEP-101 tiene deuda según el sistema.")],
                        "¿Qué debe el DEP-101?")
    tipos = [type(m).__name__ for m in r["mensajes"]]
    reportar("G1", "Ciclo completo con herramienta real", r,
             tipos == ["HumanMessage", "AIMessage", "ToolMessage", "AIMessage"])

    # G2 · la persona rechaza
    ref = f"S05-G2-{int(time.time())}"
    r, pedidas = await correr(herramientas, [
        pedir("preparar_registro_pago", {**PRUEBA, "referencia_pago": ref}),
        lambda ms: pedir("confirmar_registro_pago", {"testigo": testigo_de(ms)}),
        AIMessage(content="Entendido, no registré el pago.")],
        "Registra 1 sol de prueba", aprobar=False)
    no_ejecuto = resultado(r, "confirmar_registro_pago").get("ok") is not True
    reportar("G2", "Aprobación humana: rechazo", r, len(pedidas) == 1 and no_ejecuto, pedidas)

    # G3 · bucle infinito
    r, _ = await correr(herramientas, [pedir("consultar_cargo", {"cargo_id": "ALQ-202609-DEP-101"})],
                        "Consulta en bucle", bucle=True)
    reportar("G3", "Guarda de iteraciones + escalamiento", r,
             r["cortado"] and r["escalamiento"] is not None)
    print("    escalamiento guardado:", json.dumps(
        {k: r["escalamiento"][k] for k in ("motivo", "recomendacion")}, ensure_ascii=False))
    print("    herramientas registradas en el escalamiento:", len(r["escalamiento"]["herramientas_usadas"]))

    # G4 · testigo inventado (aunque la persona apruebe)
    r, pedidas = await correr(herramientas, [
        pedir("confirmar_registro_pago", {"testigo": "TST-INVENTADO"}),
        AIMessage(content="No fue posible registrar.")], "Confirma el pago", aprobar=True)
    reportar("G4", "Testigo inventado rechazado por el servidor", r,
             resultado(r, "confirmar_registro_pago").get("ok") is False, pedidas)

    # G5 · registro aprobado
    if "--escribir" in sys.argv:
        ref = f"S05-G5-{int(time.time())}"
        r, pedidas = await correr(herramientas, [
            pedir("preparar_registro_pago", {**PRUEBA, "referencia_pago": ref}),
            lambda ms: pedir("confirmar_registro_pago", {"testigo": testigo_de(ms)}),
            AIMessage(content="Pago registrado.")], "Registra 1 sol de prueba", aprobar=True)
        conf = resultado(r, "confirmar_registro_pago")
        reportar("G5", "Registro aprobado por la persona", r, conf.get("ok") is True, pedidas)
        print("    resultado del servidor:", json.dumps(conf, ensure_ascii=False))
    else:
        print("\n(G5 omitida: ejecutar con --escribir para registrar S/ 1.00 en el cargo de prueba)")

    print("\nRESUMEN:", ", ".join(f"{c} {'✓' if p else '✗'}" for c, p in resultados))


asyncio.run(main())
