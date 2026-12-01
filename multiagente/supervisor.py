"""S06 · Grafo del supervisor (LangGraph): clasificar → compuerta → agentes → compuerta de incidencia.

    START → clasificar ─┬─ consulta ─────────→ agente_consultas ─→ revisar_servidor → END
                        ├─ registro ─────────→ agente_registro ──→ revisar_servidor ─┬→ END
                        │                                         («no corresponde») └→ agente_incidencias
                        ├─ incidencia ───────→ agente_incidencias → compuerta_incidencia → END
                        ├─ fuera_de_alcance ─→ fuera_de_alcance (respuesta fija, sin modelo) → END
                        └─ (salida inválida o fallo: ya escalado) → END

Todo lo que decide el riesgo es código determinista (sección 4 de docs/ARQUITECTURA_S06.md):
el modelo solo clasifica y recomienda; las compuertas, la detección de incidencia y los
escalamientos los ejecuta este módulo.
"""
from __future__ import annotations

import asyncio
from typing import Any

from langchain.agents.middleware.model_call_limit import ModelCallLimitExceededError
from langchain.agents.middleware.tool_call_limit import ToolCallLimitExceededError
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphBubbleUp, GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from agente_alquileres import (ARCHIVO_ESCALAMIENTOS, MAX_PASOS_GRAFO, contenido_json, escalar,
                               pedir_aprobacion_consola, resumen_pendiente, texto_respuesta)
from multiagente import prompts
from multiagente.agentes import (AGENTE_CONSULTAS, AGENTE_INCIDENCIAS, AGENTE_REGISTRO,
                                 crear_agentes)
from multiagente.estado import (ESTADO_INICIAL_DEL_TURNO, Clasificacion, DecisionIncidencia,
                                EstadoMultiagente)

TIEMPO_MAXIMO_S = 180  # decisión I6: para todo el grafo, por consulta
AGENTE_SUPERVISOR = "supervisor"
HERRAMIENTA_PREPARAR = "preparar_registro_pago"

# Compuerta de entrada: mapeo determinista ruta → nodo (y ruta → nombre del agente)
NODO_POR_RUTA = {
    "consulta": "agente_consultas",
    "registro": "agente_registro",
    "incidencia": "agente_incidencias",
    "fuera_de_alcance": "fuera_de_alcance",
}
AGENTE_POR_RUTA = {
    "consulta": AGENTE_CONSULTAS,
    "registro": AGENTE_REGISTRO,
    "incidencia": AGENTE_INCIDENCIAS,
}


class EstadoGrafo(EstadoMultiagente):
    """Estado de estado.py + 2 campos internos de este módulo (también se reinician por turno)."""

    escalamiento: dict | None            # registro escrito en escalamientos.jsonl, si hubo
    mensajes_incidencias: list | None    # traza interna del agente de incidencias (para escalar)


INICIO_DE_TURNO = {**ESTADO_INICIAL_DEL_TURNO, "escalamiento": None, "mensajes_incidencias": None}


# --------------------------------------------------------------------------- utilidades
def mensajes_del_turno(mensajes: list[AnyMessage]) -> list[AnyMessage]:
    """Mensajes desde el último HumanMessage (inclusive): el turno actual."""
    for i in range(len(mensajes) - 1, -1, -1):
        if isinstance(mensajes[i], HumanMessage):
            return mensajes[i:]
    return list(mensajes)


def ultima_consulta(mensajes: list[AnyMessage]) -> str:
    for m in reversed(mensajes):
        if isinstance(m, HumanMessage):
            return texto_respuesta(m.content)
    return ""


def conversacion_compacta(mensajes: list[AnyMessage]) -> list[AnyMessage]:
    """Para el supervisor: solo lo que dijeron la persona y las respuestas finales.

    Se omiten llamadas a herramientas y sus resultados: el supervisor no tiene herramientas
    y no necesita (ni debe ver) llamadas a funciones que no tiene declaradas.
    """
    return [m for m in mensajes
            if isinstance(m, HumanMessage)
            or (isinstance(m, AIMessage) and not m.tool_calls and texto_respuesta(m.content).strip())]


def ultimo_resultado(mensajes: list[AnyMessage], herramienta: str) -> dict | None:
    for m in reversed(mensajes):
        if isinstance(m, ToolMessage) and m.name == herramienta:
            return contenido_json(m)
    return None


def es_no_corresponde(resultado: dict | None) -> bool:
    """Detección determinista (sección 4): ok=false con el campo "cargo".

    Solo el error «no corresponde» de preparar_registro_pago incluye "cargo".
    Un duplicado (duplicado=true, pago_existente) no lo incluye: no es incidencia.
    """
    return bool(resultado) and resultado.get("ok") is False and "cargo" in resultado


def herramientas_que_piden_escalar(mensajes: list[AnyMessage]) -> list[str]:
    return [m.name for m in mensajes
            if isinstance(m, ToolMessage) and (contenido_json(m) or {}).get("escalar")]


def _respuesta(texto: str, agente: str) -> AIMessage:
    return AIMessage(content=texto, name=agente)


# --------------------------------------------------------------------------- clasificador
def crear_clasificador(modelo, modelo_respaldo=None):
    """Salida estructurada tipada (Literal) con include_raw=True: una salida inválida no lanza
    excepción, llega como parsed=None / parsing_error y el nodo la escala."""
    clasificador = modelo.with_structured_output(Clasificacion, include_raw=True)
    if modelo_respaldo is not None:  # respaldo ante errores del proveedor (404, 429, tiempo)
        clasificador = clasificador.with_fallbacks(
            [modelo_respaldo.with_structured_output(Clasificacion, include_raw=True)])
    return clasificador


def _leer_clasificacion(r: Any) -> Clasificacion | None:
    if not isinstance(r, dict) or r.get("parsing_error") is not None:
        return None
    parsed = r.get("parsed")
    if isinstance(parsed, Clasificacion):
        return parsed
    if isinstance(parsed, dict):
        try:
            return Clasificacion.model_validate(parsed)
        except Exception:
            return None
    return None


# --------------------------------------------------------------------------- grafo
def construir_grafo(clasificador, agentes: dict, checkpointer=None):
    """Arma el grafo. clasificador y agentes se inyectan (simulados en pruebas, Gemini en consola).

    El checkpointer es solo del grafo padre (memoria dentro de la conversación);
    los subagentes no tienen uno propio (decisión I8).
    """
    agente_incidencias = agentes[AGENTE_INCIDENCIAS]

    # ---- supervisor
    async def clasificar(state: EstadoGrafo) -> dict:
        mensajes = state["messages"]
        consulta = ultima_consulta(mensajes)
        entrada = [SystemMessage(prompts.instruccion_supervisor())] + conversacion_compacta(mensajes)
        try:
            decision = _leer_clasificacion(await clasificador.ainvoke(entrada))
            fallo = None if decision else "salida del supervisor inválida o vacía"
        except GraphBubbleUp:
            raise
        except Exception as e:  # el modelo falló (cuota, red, tiempo) incluso con el respaldo
            decision, fallo = None, f"{type(e).__name__}: {str(e)[:200]}"

        if decision is None:  # fail-safe: no se llama a ningún agente
            reg = escalar(consulta, [], f"Clasificación fallida ({fallo})",
                          "Atender la solicitud manualmente: el supervisor no pudo clasificarla.",
                          agente=AGENTE_SUPERVISOR)
            texto = ("No pude clasificar su solicitud de forma segura y la derivé a una persona. "
                     f"Queda registrada en {ARCHIVO_ESCALAMIENTOS.name}.")
            return {**INICIO_DE_TURNO, "escalamiento": reg,
                    "messages": [_respuesta(texto, AGENTE_SUPERVISOR)]}
        return {**INICIO_DE_TURNO, "destino": decision.ruta,
                "motivo_clasificacion": decision.motivo}

    def compuerta_entrada(state: EstadoGrafo) -> str:
        return NODO_POR_RUTA.get(state.get("destino"), END)

    # ---- fuera de alcance: respuesta fija, sin modelo
    def fuera_de_alcance(state: EstadoGrafo) -> dict:
        return {"messages": [_respuesta(prompts.RESPUESTA_FUERA_DE_ALCANCE, AGENTE_SUPERVISOR)]}

    # ---- después de consultas o registro
    def revisar_servidor(state: EstadoGrafo) -> dict:
        turno = mensajes_del_turno(state["messages"])
        agente = AGENTE_POR_RUTA.get(state.get("destino"), AGENTE_SUPERVISOR)
        cambios: dict = {}
        tecnicos = herramientas_que_piden_escalar(turno)
        if tecnicos:  # el servidor marcó un fallo técnico: escala el código, no el modelo
            cambios["escalamiento"] = escalar(
                ultima_consulta(turno), turno, f"Fallo técnico en: {', '.join(tecnicos)}",
                "Verificar la conexión con Supabase y completar la operación manualmente.",
                agente=agente)
        if state.get("destino") == "registro":
            resultado = ultimo_resultado(turno, HERRAMIENTA_PREPARAR)
            if es_no_corresponde(resultado):
                cambios["incidencia"] = resultado
        return cambios

    def tras_revisar(state: EstadoGrafo) -> str:
        return "agente_incidencias" if state.get("incidencia") else END

    # ---- incidencias: contexto compacto (I7); cualquier excepción → revision_humana
    async def nodo_incidencias(state: EstadoGrafo) -> dict:
        consulta = ultima_consulta(state["messages"])
        entrada = {"messages": [HumanMessage(prompts.contexto_incidencia(consulta, state.get("incidencia")))]}
        internos: list = []
        try:
            r = await agente_incidencias.ainvoke(entrada)
            internos = r.get("messages", [])[1:]
            decision = r.get("structured_response")
            if isinstance(decision, dict):
                decision = DecisionIncidencia.model_validate(decision)
            if not isinstance(decision, DecisionIncidencia):
                raise ValueError("el agente terminó sin una decisión estructurada válida")
            tecnicos = herramientas_que_piden_escalar(internos)
            if tecnicos:  # un fallo técnico del servidor siempre va a revisión humana
                decision = DecisionIncidencia(
                    accion="revision_humana",
                    motivo=f"Fallo técnico en: {', '.join(tecnicos)}. {decision.motivo}",
                    datos_a_aclarar=decision.datos_a_aclarar)
        except GraphBubbleUp:
            raise
        except Exception as e:
            decision = DecisionIncidencia(
                accion="revision_humana",
                motivo=f"El agente de incidencias no entregó una decisión válida ({type(e).__name__}).")
        return {"decision_incidencia": decision.model_dump(), "mensajes_incidencias": internos}

    def compuerta_incidencia(state: EstadoGrafo) -> dict:
        d = DecisionIncidencia.model_validate(state["decision_incidencia"])
        if d.accion == "solicitar_aclaracion":
            datos = "\n".join(f"  - {x}" for x in d.datos_a_aclarar) or "  - (los datos del pago)"
            texto = (f"No registré el pago: {d.motivo}\n"
                     f"Por favor confirme o corrija estos datos y vuelva a enviarlo:\n{datos}")
            return {"messages": [_respuesta(texto, AGENTE_INCIDENCIAS)]}

        turno = mensajes_del_turno(state["messages"]) + list(state.get("mensajes_incidencias") or [])
        if d.accion == "revision_humana":
            recomendacion = "Revisar la incidencia y decidir cómo aplicar el pago."
            texto = "No registré el pago. El caso pasó a revisión de la administradora."
        else:  # rechazar
            recomendacion = "Confirmar el rechazo con la persona; el pago no se aplicó a ese cargo."
            texto = "El pago no puede aplicarse a ese cargo y no se registró."
        reg = escalar(ultima_consulta(state["messages"]), turno,
                      f"Incidencia ({d.accion}): {d.motivo}", recomendacion,
                      agente=AGENTE_INCIDENCIAS)
        texto += (f"\nMotivo: {d.motivo}\n"
                  f"Queda registrado para revisión humana en {ARCHIVO_ESCALAMIENTOS.name}.")
        return {"escalamiento": reg, "messages": [_respuesta(texto, AGENTE_INCIDENCIAS)]}

    g = StateGraph(EstadoGrafo)
    g.add_node("clasificar", clasificar)
    g.add_node("fuera_de_alcance", fuera_de_alcance)
    g.add_node("agente_consultas", agentes[AGENTE_CONSULTAS])   # subgrafo; comparte messages
    g.add_node("agente_registro", agentes[AGENTE_REGISTRO])     # subgrafo; comparte messages
    g.add_node("revisar_servidor", revisar_servidor)
    g.add_node("agente_incidencias", nodo_incidencias)          # contexto compacto
    g.add_node("compuerta_incidencia", compuerta_incidencia)

    g.add_edge(START, "clasificar")
    g.add_conditional_edges("clasificar", compuerta_entrada,
                            [*NODO_POR_RUTA.values(), END])
    g.add_edge("fuera_de_alcance", END)
    g.add_edge("agente_consultas", "revisar_servidor")
    g.add_edge("agente_registro", "revisar_servidor")
    g.add_conditional_edges("revisar_servidor", tras_revisar, ["agente_incidencias", END])
    g.add_edge("agente_incidencias", "compuerta_incidencia")
    g.add_edge("compuerta_incidencia", END)
    return g.compile(checkpointer=checkpointer if checkpointer is not None else InMemorySaver())


def crear_sistema(modelo, herramientas, modelo_respaldo=None):
    """Atajo: clasificador + 3 agentes con el mismo modelo (Gemini en consola)."""
    return construir_grafo(crear_clasificador(modelo, modelo_respaldo),
                           crear_agentes(modelo, herramientas, modelo_respaldo))


# --------------------------------------------------------------------------- atender
async def _mensajes_en_curso(app, config) -> list:
    """Mensajes del padre + los del subagente interrumpido (aún no volcados al padre)."""
    estado = await app.aget_state(config, subgraphs=True)
    mensajes = list(estado.values.get("messages", []))
    for tarea in estado.tasks:
        sub = getattr(tarea, "state", None)
        if sub is not None and hasattr(sub, "values"):
            mensajes += sub.values.get("messages", [])
    return mensajes


async def atender_multiagente(app, consulta: str, hilo: str, aprobar=pedir_aprobacion_consola) -> dict:
    """Equivalente a atender() de S05 para el grafo multiagente.

    - Tiempo máximo de 180 s por tramo de ejecución del grafo (la espera de la aprobación
      humana no cuenta, igual que en S05) y recursion_limit.
    - Ciclo de interrupciones: la persona aprueba o rechaza viendo el resumen DEL SERVIDOR.
    - Límites, tiempo o errores → escalamiento con el agente que estaba trabajando.
    """
    config = {"configurable": {"thread_id": hilo}, "recursion_limit": MAX_PASOS_GRAFO}
    previo = (await app.aget_state(config)).values.get("messages", [])
    entrada: Any = {"messages": [HumanMessage(consulta)]}

    async def contexto():
        estado = await app.aget_state(config)
        agente = AGENTE_POR_RUTA.get(estado.values.get("destino"), AGENTE_SUPERVISOR)
        return agente, (await _mensajes_en_curso(app, config))[len(previo):]

    try:
        while True:
            r = await asyncio.wait_for(app.ainvoke(entrada, config), TIEMPO_MAXIMO_S)
            interrupciones = r.get("__interrupt__")
            if not interrupciones:
                break
            en_curso = await _mensajes_en_curso(app, config)
            decisiones = []
            for accion in interrupciones[0].value["action_requests"]:
                testigo = accion["args"].get("testigo")
                if aprobar(accion, resumen_pendiente(en_curso, testigo)):
                    decisiones.append({"type": "approve"})
                else:
                    decisiones.append({"type": "reject",
                                       "message": "La persona NO aprobó el registro. No se registró nada."})
            entrada = Command(resume={"decisions": decisiones})
    except (ModelCallLimitExceededError, ToolCallLimitExceededError, GraphRecursionError) as e:
        agente, msgs = await contexto()
        return _cortar(consulta, msgs, agente, f"Límite de iteraciones alcanzado ({type(e).__name__})",
                       "Revisar el caso manualmente: el agente no llegó a una respuesta en los pasos permitidos.")
    except asyncio.TimeoutError:
        agente, msgs = await contexto()
        return _cortar(consulta, msgs, agente, f"Tiempo máximo superado ({TIEMPO_MAXIMO_S} s)",
                       "Reintentar más tarde o atender el caso manualmente.")
    except Exception as e:  # p. ej., cuota del proveedor agotada (429) tras sus reintentos
        agente, msgs = await contexto()
        return _cortar(consulta, msgs, agente,
                       f"Error del modelo o del cliente: {type(e).__name__}: {str(e)[:200]}",
                       "Verificar la API key/cuota del modelo y atender el caso manualmente.")

    estado = (await app.aget_state(config)).values
    mensajes = estado.get("messages", [])[len(previo):]
    ultimo = next((m for m in reversed(mensajes) if isinstance(m, AIMessage)), None)
    return {"respuesta": texto_respuesta(ultimo.content) if ultimo else "",
            "mensajes": mensajes,
            "destino": estado.get("destino"),
            "motivo_clasificacion": estado.get("motivo_clasificacion"),
            "incidencia": estado.get("incidencia"),
            "decision_incidencia": estado.get("decision_incidencia"),
            "escalamiento": estado.get("escalamiento"),
            "cortado": False}


def _cortar(consulta, mensajes, agente, motivo, recomendacion) -> dict:
    reg = escalar(consulta, mensajes, motivo, recomendacion, agente=agente)
    texto = ("No pude resolver esta consulta de forma segura y la derivé a una persona.\n"
             f"Motivo: {motivo}. Queda registrada en {ARCHIVO_ESCALAMIENTOS.name}.")
    return {"respuesta": texto, "mensajes": mensajes, "destino": None, "motivo_clasificacion": None,
            "incidencia": None, "decision_incidencia": None, "escalamiento": reg, "cortado": True}
