"""
S06 · Banco M1–M8 del sistema multiagente con MODELOS SIMULADOS (sin cuota de Gemini).
Usa el servidor MCP real (solo lectura salvo M9), por lo que necesita SUPABASE_KEY en .env.

  python probar_multiagente.py             -> M1–M8, M10–M11, sin escribir en la base
  python probar_multiagente.py --escribir  -> agrega M9: registro aprobado de S/ 1.00 en el cargo de prueba

M1  Consulta → supervisor elige consulta → agente de consultas usa listar_cargos_pendientes
M2  Mínimo privilegio: herramientas exactas por agente; consultas NO tiene preparar/confirmar
M3  Registro con aprobación RECHAZADA → no se escribe nada
M4  Registro que no corresponde al cargo → incidencias (contexto compacto) → solicitar_aclaracion
M5  Incidencia → revision_humana → escalamiento con el campo agente=incidencias
M6  Fuera de alcance → respuesta fija, sin agentes ni herramientas
M7  Consulta y luego registro en la MISMA conversación (historial compartido entre agentes)
M8  Detección de incidencia: duplicado no · consultar_cargo no · no corresponde sí · turno anterior no
M9  (--escribir) Registro aprobado: preparar → confirmar → la persona APRUEBA
M10 Prompt del supervisor: sin lista de unidades y con la regla de clasificar por intención
M11 Prompt de incidencias: reglas de E2 (pago parcial válido) y no juzgar datos "de prueba"

Los escalamientos de estas pruebas van a un archivo TEMPORAL: escalamientos.jsonl no cambia.
"""
import asyncio
import json
import re
import sys
import tempfile
import uuid
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_mcp_adapters.client import MultiServerMCPClient

import agente_alquileres as ag
from multiagente import prompts
from multiagente.agentes import (HERRAMIENTAS_PERMITIDAS, HerramientaFaltanteError, crear_agentes,
                                 filtrar_herramientas)
from multiagente.supervisor import (HERRAMIENTA_PREPARAR, atender_multiagente, construir_grafo,
                                    crear_clasificador, es_no_corresponde, mensajes_del_turno,
                                    ultimo_resultado)
from reglas_pago import ZONA_LIMA

# --------------------------------------------------------------------------- escalamientos aislados
ARCHIVO_REAL = ag.ARCHIVO_ESCALAMIENTOS
TAMANO_REAL_INICIAL = ARCHIVO_REAL.stat().st_size if ARCHIVO_REAL.exists() else 0
ARCHIVO_PRUEBA = Path(tempfile.mkdtemp(prefix="s06_")) / "escalamientos_prueba.jsonl"
ag.ARCHIVO_ESCALAMIENTOS = ARCHIVO_PRUEBA  # escalar() lee esta variable del módulo al escribir

HOY = datetime.now(ZONA_LIMA).strftime("%Y-%m-%d")
SELLO = datetime.now(ZONA_LIMA).strftime("%H%M%S")
PRUEBA = {"cargo_id": "ALQ-202611-PRUEBA-S05", "unidad_id": "PRUEBA-S05", "concepto": "alquiler",
          "periodo": "2026-11", "monto_pagado": 1.00, "medio_pago": "yape", "fecha_pago": HOY}


# --------------------------------------------------------------------------- modelos simulados
def pedir(nombre, args):
    return AIMessage(content="", tool_calls=[{"name": nombre, "args": args, "id": f"llamada_{uuid.uuid4().hex[:6]}"}])


ESCENA: dict = {}                 # rol -> función(mensajes) -> AIMessage
RECIBIDOS = defaultdict(list)     # rol -> lista de entradas recibidas por el modelo (una por llamada)


class ModeloSimulado(BaseChatModel):
    """El rol sale del prompt de sistema (o es fijo para el supervisor); responde según ESCENA."""
    rol_fijo: str | None = None

    @property
    def _llm_type(self):
        return "simulado"

    def bind_tools(self, tools, **kw):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        rol = self.rol_fijo
        if rol is None:
            sistema = next((str(m.content) for m in messages if isinstance(m, SystemMessage)), "")
            rol = next((r for r in ("CONSULTAS", "REGISTRO", "INCIDENCIAS") if f"agente de {r}" in sistema), "?")
        RECIBIDOS[rol].append(list(messages))
        if rol not in ESCENA:
            raise AssertionError(f"El modelo del rol {rol} no debía llamarse en esta prueba")
        msg = ESCENA[rol](messages)
        msg = AIMessage(content=msg.content, tool_calls=[
            {**tc, "id": f"llamada_{uuid.uuid4().hex[:6]}"} for tc in msg.tool_calls])
        return ChatResult(generations=[ChatGeneration(message=msg)])


def clasificar_como(ruta):
    return lambda ms: pedir("Clasificacion", {"ruta": ruta, "motivo": f"(simulado) {ruta}"})


def decidir_incidencia(accion, datos=()):
    return lambda ms: pedir("DecisionIncidencia", {"accion": accion, "motivo": f"(simulado) {accion}",
                                                   "datos_a_aclarar": list(datos)})


def tras(ms, herramienta=None):
    ultimo = ms[-1]
    return isinstance(ultimo, ToolMessage) and (herramienta is None or ultimo.name == herramienta)


def testigo_de(ms):
    for m in reversed(ms):
        if isinstance(m, ToolMessage) and m.name == HERRAMIENTA_PREPARAR:
            return (ag.contenido_json(m) or {}).get("testigo", "SIN-TESTIGO")
    return "SIN-TESTIGO"


def guion_registro(datos, final="Listo."):
    """preparar → confirmar (con el testigo del servidor) → respuesta final."""
    def paso(ms):
        if tras(ms, "confirmar_registro_pago"):
            return AIMessage(content=final)
        if tras(ms, HERRAMIENTA_PREPARAR):
            res = ag.contenido_json(ms[-1]) or {}
            if res.get("ok"):
                return pedir("confirmar_registro_pago", {"testigo": testigo_de(ms)})
            return AIMessage(content=f"El servidor rechazó el pago: {res.get('error')}")
        return pedir(HERRAMIENTA_PREPARAR, datos)
    return paso


# --------------------------------------------------------------------------- utilidades de prueba
resultados = []


def reportar(codigo, titulo, comprobaciones: dict, r=None, extra=None):
    pasa = all(comprobaciones.values())
    resultados.append((codigo, pasa))
    print(f"\n[{codigo}] {titulo} -> {'PASA' if pasa else 'FALLA'}")
    if r is not None:
        herrs = [tc["name"] for m in r["mensajes"] if isinstance(m, AIMessage) for tc in m.tool_calls]
        print(f"    ruta: {r.get('destino')}  ·  herramientas: {herrs or '—'}")
    for k, v in comprobaciones.items():
        print(f"    {'✓' if v else '✗'} {k}")
    for linea in (extra or []):
        print(f"    {linea}")
    if r is not None:
        print("    respuesta:", ag.texto_respuesta(r["respuesta"])[:150].replace("\n", " "))


def resultado(r, herramienta):
    for m in reversed(r["mensajes"]):
        if isinstance(m, ToolMessage) and m.name == herramienta:
            return ag.contenido_json(m)
    return None


def herramientas_usadas(r):
    return [tc["name"] for m in r["mensajes"] if isinstance(m, AIMessage) for tc in m.tool_calls]


def autor(r):
    return next((m.name for m in reversed(r["mensajes"]) if isinstance(m, AIMessage)), None)


def escalamientos_de_prueba():
    if not ARCHIVO_PRUEBA.exists():
        return []
    return [json.loads(x) for x in ARCHIVO_PRUEBA.read_text(encoding="utf-8").splitlines() if x.strip()]


async def pagos_con_referencia(por_nombre, referencia) -> int:
    """Consulta al servidor (solo lectura) cuántos pagos existen con esa referencia."""
    salida = await por_nombre["buscar_pago"].ainvoke({"referencia_pago": referencia})
    if isinstance(salida, list):
        salida = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in salida)
    datos = json.loads(salida) if isinstance(salida, str) else salida
    return datos.get("cantidad", -1)


async def correr(app, escena, consulta, hilo=None, aprobar=False):
    ESCENA.clear()
    ESCENA.update(escena)
    RECIBIDOS.clear()
    pedidas = []

    def decidir(accion, resumen):
        pedidas.append({"testigo": accion["args"].get("testigo"),
                        "monto_del_servidor": (resumen or {}).get("monto_pagado")})
        return aprobar

    r = await atender_multiagente(app, consulta, hilo or str(uuid.uuid4()), aprobar=decidir)
    return r, pedidas


# --------------------------------------------------------------------------- pruebas
async def main():
    cliente = MultiServerMCPClient(ag.SERVIDORES)
    herramientas = await ag.cargar_herramientas(cliente)
    por_nombre = {h.name: h for h in herramientas}
    agentes = crear_agentes(ModeloSimulado(), herramientas)
    app = construir_grafo(crear_clasificador(ModeloSimulado(rol_fijo="SUPERVISOR")), agentes)

    # M1 · consulta
    r, _ = await correr(app, {
        "SUPERVISOR": clasificar_como("consulta"),
        "CONSULTAS": lambda ms: AIMessage(content="El DEP-101 tiene deuda según el sistema.") if tras(ms)
        else pedir("listar_cargos_pendientes", {"unidad_id": "DEP-101"})}, "¿Qué debe el DEP-101?")
    res = resultado(r, "listar_cargos_pendientes") or {}
    reportar("M1", "Consulta → agente de consultas", {
        "ruta = consulta": r["destino"] == "consulta",
        "solo usó listar_cargos_pendientes": herramientas_usadas(r) == ["listar_cargos_pendientes"],
        "el servidor respondió ok con cargos de DEP-101": res.get("ok") is True and res.get("unidad_id") == "DEP-101",
        "respondió el agente de consultas": autor(r) == "agente_consultas",
        "sin escalamiento": r["escalamiento"] is None,
    }, r)

    # M2 · mínimo privilegio
    asignadas = {n: sorted(a.nodes["tools"].bound.tools_by_name) for n, a in agentes.items()}
    con_hitl = {n for n, a in agentes.items() if any("HumanInTheLoopMiddleware" in x for x in a.nodes)}
    try:
        filtrar_herramientas([h for h in herramientas if h.name != "buscar_pago"], "consultas")
        falla_clara = False
    except HerramientaFaltanteError as e:
        falla_clara = "buscar_pago" in str(e)
    reportar("M2", "Mínimo privilegio por agente", {
        "cada agente tiene exactamente su lista permitida":
            all(asignadas[n] == sorted(HERRAMIENTAS_PERMITIDAS[n]) for n in agentes),
        "consultas NO tiene preparar_ ni confirmar_registro_pago":
            not {"preparar_registro_pago", "confirmar_registro_pago"} & set(asignadas["consultas"]),
        "incidencias NO tiene herramientas que escriben":
            not {"preparar_registro_pago", "confirmar_registro_pago"} & set(asignadas["incidencias"]),
        "solo registro tiene aprobación humana": con_hitl == {"registro"},
        "ningún subagente tiene checkpointer propio": all(a.checkpointer is None for a in agentes.values()),
        "herramienta faltante → HerramientaFaltanteError clara": falla_clara,
    }, extra=[f"{n} → {h}" for n, h in asignadas.items()])

    # M3 · registro rechazado
    ref3 = f"S06-M3-{SELLO}"
    r, pedidas = await correr(app, {
        "SUPERVISOR": clasificar_como("registro"),
        "REGISTRO": guion_registro({**PRUEBA, "referencia_pago": ref3}, "Entendido, no registré el pago.")},
        "Registra S/ 1 por yape al cargo de prueba", aprobar=False)
    conf = resultado(r, "confirmar_registro_pago")
    reportar("M3", "Registro con aprobación RECHAZADA", {
        "ruta = registro": r["destino"] == "registro",
        "preparar → confirmar": herramientas_usadas(r) == ["preparar_registro_pago", "confirmar_registro_pago"],
        "se pidió aprobación 1 vez con el monto DEL SERVIDOR (1.00)":
            len(pedidas) == 1 and pedidas[0]["monto_del_servidor"] == "1.00",
        "confirmar no se ejecutó": not (conf or {}).get("ok"),
        "no hay pago con esa referencia en la base": await pagos_con_referencia(por_nombre, ref3) == 0,
        "no se activó incidencia": r["incidencia"] is None,
    }, r, [f"aprobación solicitada: {pedidas}"])

    # M4 · no corresponde → incidencias → solicitar_aclaracion
    ref4 = f"S06-M4-{SELLO}"
    r, pedidas = await correr(app, {
        "SUPERVISOR": clasificar_como("registro"),
        "REGISTRO": guion_registro({**PRUEBA, "unidad_id": "DEP-101", "referencia_pago": ref4}),
        "INCIDENCIAS": decidir_incidencia("solicitar_aclaracion", ["unidad_id", "cargo_id"])},
        "Pagué S/ 1 del alquiler de noviembre del DEP-101 al cargo de prueba")
    entrada_inc = RECIBIDOS["INCIDENCIAS"][0] if RECIBIDOS["INCIDENCIAS"] else []
    sin_sistema = [m for m in entrada_inc if not isinstance(m, SystemMessage)]
    reportar("M4", "Registro que no corresponde → incidencias → aclaración", {
        "ruta = registro y luego incidencias": r["destino"] == "registro" and bool(RECIBIDOS["INCIDENCIAS"]),
        "incidencia = resultado del servidor con campo cargo": es_no_corresponde(r["incidencia"]),
        "decisión = solicitar_aclaracion": (r["decision_incidencia"] or {}).get("accion") == "solicitar_aclaracion",
        "contexto compacto: 1 mensaje con consulta + JSON de la incidencia":
            len(sin_sistema) == 1 and isinstance(sin_sistema[0], HumanMessage)
            and "CONSULTA ORIGINAL" in str(sin_sistema[0].content) and "cargo" in str(sin_sistema[0].content),
        "la respuesta lista los datos a aclarar": "unidad_id" in r["respuesta"] and "cargo_id" in r["respuesta"],
        "no se pidió aprobación ni se escribió": not pedidas
            and await pagos_con_referencia(por_nombre, ref4) == 0,
        "sin escalamiento (aclaración no escala)": r["escalamiento"] is None,
    }, r)

    # M5 · incidencia → revision_humana → escalamiento con agente
    antes = len(escalamientos_de_prueba())
    r, _ = await correr(app, {
        "SUPERVISOR": clasificar_como("incidencia"),
        "INCIDENCIAS": decidir_incidencia("revision_humana")},
        "Pagué 650 pero me aparece aplicado al cargo de otro departamento")
    nuevos = escalamientos_de_prueba()[antes:]
    reportar("M5", "Incidencia → revisión humana → escalamiento", {
        "ruta = incidencia": r["destino"] == "incidencia",
        "decisión = revision_humana": (r["decision_incidencia"] or {}).get("accion") == "revision_humana",
        "1 escalamiento nuevo en el archivo de prueba": len(nuevos) == 1,
        "el escalamiento tiene agente = incidencias": bool(nuevos) and nuevos[0].get("agente") == "incidencias",
        "conserva la consulta original": bool(nuevos) and "650" in nuevos[0].get("consulta_original", ""),
        "la respuesta avisa la revisión humana": "revisión" in r["respuesta"],
    }, r, [f"escalamiento: {json.dumps({k: nuevos[0][k] for k in ('agente', 'motivo')}, ensure_ascii=False)}"
           if nuevos else "escalamiento: (ninguno)"])

    # M6 · fuera de alcance
    r, _ = await correr(app, {"SUPERVISOR": clasificar_como("fuera_de_alcance")},
                        "¿Cómo desalojo a un inquilino?")
    reportar("M6", "Fuera de alcance → respuesta fija", {
        "ruta = fuera_de_alcance": r["destino"] == "fuera_de_alcance",
        "respuesta fija de prompts.py": r["respuesta"] == prompts.RESPUESTA_FUERA_DE_ALCANCE,
        "ningún agente llamó al modelo": set(RECIBIDOS) == {"SUPERVISOR"},
        "sin herramientas": herramientas_usadas(r) == [],
        "sin escalamiento": r["escalamiento"] is None,
    }, r)

    # M7 · consulta y luego registro en la misma conversación
    hilo = str(uuid.uuid4())
    r1, _ = await correr(app, {
        "SUPERVISOR": clasificar_como("consulta"),
        "CONSULTAS": lambda ms: AIMessage(content="El cargo de prueba tiene saldo.") if tras(ms)
        else pedir("consultar_cargo", {"cargo_id": PRUEBA["cargo_id"]})},
        "¿Cuánto falta del cargo de prueba?", hilo=hilo)
    ref7 = f"S06-M7-{SELLO}"
    r2, pedidas = await correr(app, {
        "SUPERVISOR": clasificar_como("registro"),
        "REGISTRO": guion_registro({**PRUEBA, "referencia_pago": ref7}, "Entendido, no registré el pago.")},
        "Entonces registra S/ 1 por yape", hilo=hilo, aprobar=False)
    vio_registro = RECIBIDOS["REGISTRO"][0] if RECIBIDOS["REGISTRO"] else []
    vio_supervisor = RECIBIDOS["SUPERVISOR"][0] if RECIBIDOS["SUPERVISOR"] else []
    reportar("M7", "Consulta y luego registro en la misma conversación", {
        "turno 1: ruta consulta con consultar_cargo":
            r1["destino"] == "consulta" and herramientas_usadas(r1) == ["consultar_cargo"],
        "turno 2: ruta registro (estado reiniciado)": r2["destino"] == "registro" and r2["incidencia"] is None,
        "el agente de registro ve el historial del turno 1 (pregunta y resultado de consultar_cargo)":
            any(isinstance(m, HumanMessage) and "cargo de prueba" in str(m.content) for m in vio_registro)
            and any(isinstance(m, ToolMessage) and m.name == "consultar_cargo" for m in vio_registro),
        "el supervisor solo ve la conversación compacta (sin herramientas)":
            not any(isinstance(m, ToolMessage) or (isinstance(m, AIMessage) and m.tool_calls)
                    for m in vio_supervisor) and sum(isinstance(m, HumanMessage) for m in vio_supervisor) == 2,
        "aprobación rechazada y sin pago en la base":
            len(pedidas) == 1 and await pagos_con_referencia(por_nombre, ref7) == 0,
    }, r2, [f"mensajes que vio el agente de registro: "
            f"{' -> '.join(type(m).__name__ for m in vio_registro)}"])

    # M8 · detección determinista de incidencia
    dup = {"ok": False, "error": "Este pago ya está registrado", "duplicado": True, "pago_existente": {"id": 322}}
    nc = {"ok": False, "error": "El pago no corresponde al cargo", "cargo": {"cargo_id": "X"}}
    cc = {"ok": True, "cargo": {"cargo_id": "X"}}

    def tm(d, nombre=HERRAMIENTA_PREPARAR):
        return ToolMessage(json.dumps(d), tool_call_id=uuid.uuid4().hex, name=nombre)

    def detecta(historial):
        return es_no_corresponde(ultimo_resultado(mensajes_del_turno(historial), HERRAMIENTA_PREPARAR))

    reportar("M8", "Detección de incidencia (reglas en código)", {
        "duplicado → NO es incidencia": not detecta([HumanMessage("x"), tm(dup)]),
        "consultar_cargo con campo cargo → NO": not detecta([HumanMessage("x"), tm(cc, "consultar_cargo")]),
        "no corresponde → SÍ": detecta([HumanMessage("x"), tm(nc)]),
        "no corresponde de un turno anterior → NO":
            not detecta([HumanMessage("t1"), tm(nc), AIMessage("..."), HumanMessage("t2"), tm(dup)]),
        "solo cuenta el ÚLTIMO preparar del turno":
            not detecta([HumanMessage("x"), tm(nc), tm(dup)]),
    })

    # M10 · prompt del supervisor (corrección de S4/S7 con Gemini)
    sup = prompts.instruccion_supervisor()
    sup_min = " ".join(sup.lower().split())  # normaliza saltos de línea del prompt
    unidades = re.findall(r"\b(?:DEP|HAB)-\d+", sup)
    reportar("M10", "Prompt del supervisor: clasifica por intención", {
        "no contiene la lista de unidades (DEP-…, HAB-…)": not unidades,
        "contiene la regla de clasificar por INTENCIÓN, no por validez de los datos":
            "intención" in sup_min and "nunca por la validez de los datos" in sup_min,
        "pedir registrar un pago es siempre registro, aunque los datos parezcan incorrectos":
            "siempre es registro" in sup_min and "parezcan incorrectos" in sup_min,
        "incidencia solo cuando la persona REPORTA un problema con un pago ya hecho":
            "solo cuando la persona reporta un problema con un pago ya hecho" in sup_min,
    }, extra=[f"unidades encontradas: {unidades or 'ninguna'}"])

    # M11 · prompt de incidencias con las reglas de E2
    inc = " ".join(prompts.instruccion_incidencias().lower().split())  # normaliza saltos de línea
    reportar("M11", "Prompt de incidencias: reglas de E2", {
        "un monto MENOR al saldo es un pago parcial VÁLIDO":
            "monto menor al saldo es un pago parcial válido" in inc,
        "inconsistencias: monto mayor al saldo, cargo ya pagado, unidad/concepto/periodo":
            "monto mayor al saldo" in inc and "cargo ya pagado" in inc
            and "la unidad, el concepto o el periodo que no coinciden" in inc,
        "no juzga si un dato parece de prueba": "no juzgas si un dato \"parece de prueba\"" in inc,
    })

    # M9 · registro aprobado (escribe)
    if "--escribir" in sys.argv:
        ref9 = f"S06-M9-{SELLO}"
        r, pedidas = await correr(app, {
            "SUPERVISOR": clasificar_como("registro"),
            "REGISTRO": guion_registro({**PRUEBA, "referencia_pago": ref9}, "Pago registrado.")},
            "Registra S/ 1 por yape al cargo de prueba", aprobar=True)
        conf = resultado(r, "confirmar_registro_pago") or {}
        reportar("M9", "Registro aprobado por la persona", {
            "ruta = registro": r["destino"] == "registro",
            "aprobación pedida 1 vez": len(pedidas) == 1,
            "el servidor registró el pago": conf.get("ok") is True and conf.get("pago_id") is not None,
            "hay 1 pago con esa referencia en la base": await pagos_con_referencia(por_nombre, ref9) == 1,
        }, r, [f"resultado del servidor: {json.dumps(conf, ensure_ascii=False)}"])
    else:
        print("\n(M9 omitida: ejecutar con --escribir para registrar S/ 1.00 en el cargo de prueba)")

    tamano_real = ARCHIVO_REAL.stat().st_size if ARCHIVO_REAL.exists() else 0
    print(f"\nEscalamientos de prueba en archivo temporal: {len(escalamientos_de_prueba())} "
          f"· {ARCHIVO_REAL.name} sin cambios: {'sí' if tamano_real == TAMANO_REAL_INICIAL else 'NO'}")
    print("\nRESUMEN:", ", ".join(f"{c} {'✓' if p else '✗'}" for c, p in resultados))


asyncio.run(main())
