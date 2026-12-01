"""
Agente de gestión de pagos de alquiler · LangChain + MCP
Se conecta al servidor MCP de alquileres, carga sus herramientas y razona con ellas.

Ejecutar:
  python agente_alquileres.py                          -> conversación en consola
  python agente_alquileres.py "¿Qué debe el DEP-101?"  -> una sola consulta
  python agente_alquileres.py --herramientas           -> solo lista lo que expone el servidor (Fase 4)
  python agente_alquileres.py --diagnostico            -> prueba cada modelo (tiempo o error exacto)

Guardas en código (diapositivas 27 y 28), no solo en la instrucción:
  1. Límite de iteraciones: llamadas al modelo, llamadas a herramientas y pasos del grafo.
  2. Tiempo máximo por consulta.
  3. Aprobación humana obligatoria antes de confirmar_registro_pago.
  4. Escalamiento a una persona con el contexto completo (escalamientos.jsonl).
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
import warnings
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.agents.middleware import (HumanInTheLoopMiddleware, ModelCallLimitMiddleware,
                                         ModelFallbackMiddleware, ToolCallLimitMiddleware)
from langchain.agents.middleware.model_call_limit import ModelCallLimitExceededError
from langchain.agents.middleware.tool_call_limit import ToolCallLimitExceededError
from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from reglas_pago import ZONA_LIMA

BASE = Path(__file__).resolve().parent
load_dotenv(BASE / ".env")

# Los modelos Gemini 3.x usan valores de muestreo fijos e ignoran temperature=0.
# Se mantiene temperature=0 (diap. 24) y se silencia el aviso repetido.
warnings.filterwarnings("ignore", message=".*fixed sampling defaults.*")

# --------------------------------------------------------------------------- límites
MAX_LLAMADAS_MODELO = 8        # por consulta
MAX_LLAMADAS_HERRAMIENTAS = 8  # por consulta
MAX_PASOS_GRAFO = 80           # respaldo de LangGraph (cada vuelta usa varios pasos internos)
TIEMPO_MAXIMO_S = 120          # por consulta
# Por llamada al modelo: falla rápido para que el respaldo alcance a responder.
# (Por defecto la librería de Gemini reintenta 6 veces sin límite de tiempo.)
REINTENTOS_MODELO = 1
TIEMPO_LLAMADA_MODELO_S = 40
ARCHIVO_ESCALAMIENTOS = BASE / "escalamientos.jsonl"
HERRAMIENTA_CON_EFECTO = "confirmar_registro_pago"

SERVIDORES = {
    "alquileres": {
        "command": sys.executable,
        "args": [str(BASE / "servidor_alquileres.py")],
        "transport": "stdio",
    }
}


def instruccion() -> str:
    hoy = datetime.now(ZONA_LIMA).strftime("%Y-%m-%d")
    return f"""Eres el asistente de cobranzas de un negocio familiar de alquiler de inmuebles
(8 departamentos DEP-101 … DEP-402 y 2 habitaciones HAB-01, HAB-02). Hoy es {hoy} (Lima).

QUÉ HACES: consultar cargos y saldos, listar deudas por unidad, buscar pagos registrados
y registrar pagos cuando la persona entrega todos los datos.

QUÉ NO HACES (y qué haces en su lugar):
- No inventas cargos, saldos, referencias ni pagos: si no lo devolvió una herramienta, no lo afirmas.
- No anulas, editas ni corriges pagos o saldos ya registrados: derivas a la administradora.
- No registras un pago sin la aprobación de la persona: el sistema se la pide antes de ejecutar.
- No das asesoría legal, de desalojo, de cobro judicial ni temas ajenos a los cobros:
  indicas que no corresponde y derivas a la administradora.

REGLAS:
- Consulta con una herramienta antes de afirmar cualquier dato.
- Para registrar necesitas: cargo_id (o unidad, concepto y periodo para identificarlo),
  monto, medio de pago, referencia de la operación y fecha de pago. Si falta alguno,
  pregúntalo; nunca supongas la referencia, la fecha ni el medio.
- Registro: primero preparar_registro_pago. Si devuelve ok=true, llama de inmediato a
  confirmar_registro_pago con el testigo: el sistema mostrará el resumen a la persona y
  solo se ejecutará si ella lo aprueba. Si la persona rechaza, no insistas.
- Si una herramienta devuelve ok=false, lee "error" y sigue "que_hacer". No repitas la
  misma llamada con los mismos datos.
- Si un pago ya está registrado (duplicado), informa el pago existente y no lo registres otra vez.
- Responde en español, breve, con montos en soles (S/).
"""


# --------------------------------------------------------------------------- utilidades
def contenido_json(msg: ToolMessage) -> dict | None:
    """El adaptador MCP puede entregar texto o una lista de bloques: se normaliza a dict."""
    c = msg.content
    if isinstance(c, list):
        c = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in c)
    try:
        return json.loads(c)
    except (TypeError, json.JSONDecodeError):
        return None


def escalar(consulta: str, mensajes: list, motivo: str, recomendacion: str,
            agente: str | None = None) -> dict:
    """Guarda 2 · entrega el caso a una persona con todo el contexto (diap. 27).

    agente: solo lo usa el sistema multiagente de S06 para indicar qué agente escaló.
    Si es None (S05), el registro conserva exactamente el formato original.
    """
    usadas = [{"herramienta": tc["name"], "argumentos": tc["args"]}
              for m in mensajes if isinstance(m, AIMessage) for tc in m.tool_calls]
    datos = [{"herramienta": m.name, "resultado": contenido_json(m) or str(m.content)[:500]}
             for m in mensajes if isinstance(m, ToolMessage)]
    registro = {
        "fecha_hora": datetime.now(ZONA_LIMA).isoformat(timespec="seconds"),
        "consulta_original": consulta,
        "motivo": motivo,
        "herramientas_usadas": usadas,
        "datos_obtenidos": datos,
        "recomendacion": recomendacion,
    }
    if agente is not None:
        registro["agente"] = agente
    with ARCHIVO_ESCALAMIENTOS.open("a", encoding="utf-8") as f:
        f.write(json.dumps(registro, ensure_ascii=False, default=str) + "\n")
    return registro


def resumen_pendiente(mensajes: list, testigo: str) -> dict | None:
    """Busca el resumen que el SERVIDOR devolvió para este testigo (no el texto del modelo)."""
    for m in reversed(mensajes):
        if isinstance(m, ToolMessage) and m.name == "preparar_registro_pago":
            d = contenido_json(m)
            if d and d.get("testigo") == testigo:
                return d.get("resumen")
    return None


def pedir_aprobacion_consola(accion: dict, resumen: dict | None) -> bool:
    """Guarda 3 · la persona aprueba o rechaza en la consola."""
    print("\n" + "=" * 62)
    print(" APROBACIÓN REQUERIDA · se va a REGISTRAR un pago en Supabase")
    print("=" * 62)
    if resumen:
        for k in ("cargo_id", "unidad_id", "concepto", "periodo", "monto_pagado", "medio_pago",
                  "referencia_pago", "fecha_pago", "tipo_pago", "saldo_actual", "saldo_resultante",
                  "estado_resultante"):
            print(f"  {k:<18} {resumen.get(k, '')}")
    else:
        print("  (No se encontró un resumen del servidor para este testigo)")
    print(f"  {'testigo':<18} {accion['args'].get('testigo')}")
    return input("¿Aprueba el registro? (s/n): ").strip().lower() in ("s", "si", "sí")


# --------------------------------------------------------------------------- agente
async def cargar_herramientas(cliente: MultiServerMCPClient, mostrar: bool = True):
    """Fase 4 · descubre las capacidades del servidor antes de crear el agente."""
    herramientas = []
    for servidor in SERVIDORES:
        hs = await cliente.get_tools(server_name=servidor)
        herramientas += hs
        if mostrar:
            print(f"Servidor MCP «{servidor}»: {len(hs)} herramientas")
            for h in hs:
                efecto = "  (MODIFICA DATOS)" if h.name == HERRAMIENTA_CON_EFECTO else ""
                print(f"  - {h.name}{efecto}")
    return herramientas


def crear_agente(modelo, herramientas, modelo_respaldo=None):
    middleware = [
        # Guarda 1 · límites de iteración (lanzan excepción -> escalamiento)
        ModelCallLimitMiddleware(run_limit=MAX_LLAMADAS_MODELO, exit_behavior="error"),
        ToolCallLimitMiddleware(run_limit=MAX_LLAMADAS_HERRAMIENTAS, exit_behavior="error"),
        # Como máximo una escritura por consulta
        ToolCallLimitMiddleware(tool_name=HERRAMIENTA_CON_EFECTO, run_limit=1),
        # Guarda 3 · aprobación humana antes de la única herramienta con efecto
        HumanInTheLoopMiddleware(interrupt_on={HERRAMIENTA_CON_EFECTO: {
            "allowed_decisions": ["approve", "reject"],
            "description": "Registrar un pago y actualizar el saldo del cargo"}}),
    ]
    if modelo_respaldo is not None:  # mismo patrón principal/respaldo de E3
        middleware.insert(0, ModelFallbackMiddleware(modelo_respaldo))
    return create_agent(modelo, herramientas, system_prompt=instruccion(),
                        middleware=middleware, checkpointer=InMemorySaver())


async def atender(agente, consulta: str, hilo: str, aprobar=pedir_aprobacion_consola) -> dict:
    """Ejecuta una consulta con todas las guardas. Devuelve respuesta, mensajes y escalamiento."""
    config = {"configurable": {"thread_id": hilo}, "recursion_limit": MAX_PASOS_GRAFO}
    previo = agente.get_state(config).values.get("messages", [])
    entrada = {"messages": [HumanMessage(consulta)]}

    def nuevos():
        return agente.get_state(config).values.get("messages", [])[len(previo):]

    try:
        while True:
            r = await asyncio.wait_for(agente.ainvoke(entrada, config), TIEMPO_MAXIMO_S)
            interrupciones = r.get("__interrupt__")
            if not interrupciones:
                break
            decisiones = []
            for accion in interrupciones[0].value["action_requests"]:
                testigo = accion["args"].get("testigo")
                if aprobar(accion, resumen_pendiente(r["messages"], testigo)):
                    decisiones.append({"type": "approve"})
                else:
                    decisiones.append({"type": "reject",
                                       "message": "La persona NO aprobó el registro. No se registró nada."})
            entrada = Command(resume={"decisions": decisiones})
    except (ModelCallLimitExceededError, ToolCallLimitExceededError, GraphRecursionError) as e:
        return _cortar(consulta, nuevos(), f"Límite de iteraciones alcanzado ({type(e).__name__})",
                       "Revisar el caso manualmente: el agente no llegó a una respuesta en los pasos permitidos.")
    except asyncio.TimeoutError:
        return _cortar(consulta, nuevos(), f"Tiempo máximo superado ({TIEMPO_MAXIMO_S} s)",
                       "Reintentar más tarde o atender el caso manualmente.")
    except Exception as e:  # p. ej., cuota del proveedor agotada (429) tras sus reintentos
        return _cortar(consulta, nuevos(), f"Error del modelo o del cliente: {type(e).__name__}: {str(e)[:200]}",
                       "Verificar la API key/cuota del modelo y atender el caso manualmente.")

    mensajes = nuevos()
    tecnicos = [m.name for m in mensajes if isinstance(m, ToolMessage)
                and (contenido_json(m) or {}).get("escalar")]
    escalamiento = None
    if tecnicos:  # Guarda 2 decidida por código: el servidor marcó un fallo que requiere persona
        escalamiento = escalar(consulta, mensajes, f"Fallo técnico en: {', '.join(tecnicos)}",
                               "Verificar la conexión con Supabase y completar la operación manualmente.")
    return {"respuesta": mensajes[-1].content if mensajes else "", "mensajes": mensajes,
            "escalamiento": escalamiento, "cortado": False}


def _cortar(consulta, mensajes, motivo, recomendacion) -> dict:
    reg = escalar(consulta, mensajes, motivo, recomendacion)
    texto = ("No pude resolver esta consulta de forma segura y la derivé a una persona.\n"
             f"Motivo: {motivo}. Queda registrada en {ARCHIVO_ESCALAMIENTOS.name}.")
    return {"respuesta": texto, "mensajes": mensajes, "escalamiento": reg, "cortado": True}


def texto_respuesta(contenido) -> str:
    if isinstance(contenido, list):  # algunos modelos devuelven bloques
        return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in contenido)
    return str(contenido)


def modelo_que_respondio(mensajes: list) -> str | None:
    """Nombre del modelo que generó la última respuesta (principal o respaldo)."""
    for m in reversed(mensajes):
        if isinstance(m, AIMessage):
            meta = m.response_metadata or {}
            return meta.get("model_name") or meta.get("model")
    return None


def mostrar_traza(mensajes: list) -> None:
    """Evidencia del ciclo: qué herramienta pidió el modelo y qué devolvió el servidor."""
    for m in mensajes:
        if isinstance(m, AIMessage):
            for tc in m.tool_calls:
                print(f"  → {tc['name']}({json.dumps(tc['args'], ensure_ascii=False)})")
        elif isinstance(m, ToolMessage):
            d = contenido_json(m) or {}
            estado = "ok" if d.get("ok") else f"error: {d.get('error', str(m.content)[:80])}"
            print(f"  ← {m.name}: {estado}")
    usado = modelo_que_respondio(mensajes)
    if usado:
        print(f"  (respondió el modelo: {usado})")


def _iniciar(nombre: str):
    return init_chat_model(nombre, temperature=0, max_retries=REINTENTOS_MODELO,
                           timeout=TIEMPO_LLAMADA_MODELO_S)


def crear_modelo():
    nombre = os.getenv("MODELO", "google_genai:gemini-3.5-flash-lite")
    respaldo = os.getenv("MODELO_RESPALDO")
    return _iniciar(nombre), (_iniciar(respaldo) if respaldo else None), nombre


async def diagnosticar_modelos() -> None:
    """Prueba cada modelo por separado: tiempo de respuesta o error exacto (429, 404, 503…)."""
    import time
    for etiqueta, nombre in (("principal", os.getenv("MODELO", "google_genai:gemini-3.5-flash-lite")),
                             ("respaldo", os.getenv("MODELO_RESPALDO"))):
        if not nombre:
            continue
        inicio = time.perf_counter()
        try:
            r = await _iniciar(nombre).ainvoke("Responde solo: ok")
            print(f"[{etiqueta}] {nombre}: responde en {time.perf_counter() - inicio:.1f} s "
                  f"-> {texto_respuesta(r.content)[:40]!r}")
        except Exception as e:
            print(f"[{etiqueta}] {nombre}: FALLA en {time.perf_counter() - inicio:.1f} s -> "
                  f"{type(e).__name__}: {str(e).splitlines()[0][:220]}")


async def main(argumentos: list[str]):
    if "--diagnostico" in argumentos:
        await diagnosticar_modelos()
        return

    cliente = MultiServerMCPClient(SERVIDORES)
    herramientas = await cargar_herramientas(cliente)
    if "--herramientas" in argumentos:
        return

    try:
        modelo, respaldo, nombre = crear_modelo()
    except Exception as e:  # clave ausente, proveedor no instalado, nombre de modelo inválido
        print(f"\nNo se pudo crear el modelo «{os.getenv('MODELO', 'google_genai:gemini-3.5-flash-lite')}»: {str(e).splitlines()[0][:200]}\n"
              "Qué hacer: revisar MODELO y GOOGLE_API_KEY en el archivo .env "
              "(o la clave del proveedor elegido).", file=sys.stderr)
        sys.exit(1)
    agente = crear_agente(modelo, herramientas, respaldo)
    print(f"Modelo: {nombre}" + (f" (respaldo: {os.getenv('MODELO_RESPALDO')})" if respaldo else ""))

    consulta_unica = " ".join(a for a in argumentos if not a.startswith("--"))
    hilo = str(uuid.uuid4())
    if consulta_unica:
        r = await atender(agente, consulta_unica, hilo)
        mostrar_traza(r["mensajes"])
        print("\nAgente:", texto_respuesta(r["respuesta"]))
        return

    print("Escriba su consulta. Comandos: /nuevo (nueva conversación), /salir.\n")
    while True:
        try:
            consulta = input("Usted: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if consulta in ("/salir", "salir"):
            break
        if consulta == "/nuevo":
            hilo = str(uuid.uuid4())
            print("(Nueva conversación: el agente no recuerda la anterior)\n")
            continue
        if not consulta:
            continue
        r = await atender(agente, consulta, hilo)
        mostrar_traza(r["mensajes"])
        print("\nAgente:", texto_respuesta(r["respuesta"]), "\n")
        if r["cortado"]:
            hilo = str(uuid.uuid4())  # tras un corte se empieza limpio


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
