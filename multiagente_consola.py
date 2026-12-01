"""
S06 · Consola del sistema multiagente de cobranzas (supervisor + 3 agentes) sobre el servidor MCP.

Ejecutar:
  python multiagente_consola.py                          -> conversación en consola (/nuevo, /salir)
  python multiagente_consola.py "¿Qué debe el DEP-101?"  -> una sola consulta
  python multiagente_consola.py --herramientas           -> cada agente → sus herramientas (sin modelo)
  python multiagente_consola.py --diagnostico            -> prueba cada modelo (igual que S05)

Diseño: docs/ARQUITECTURA_S06.md. Las guardas, la aprobación humana y los escalamientos son
los de S05; en la consola real los escalamientos sí se escriben en escalamientos.jsonl.
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid

from langchain_core.messages import AIMessage, ToolMessage
from langchain_mcp_adapters.client import MultiServerMCPClient

from agente_alquileres import (HERRAMIENTA_CON_EFECTO, SERVIDORES, cargar_herramientas,
                               crear_modelo, diagnosticar_modelos, mostrar_traza,
                               pedir_aprobacion_consola, texto_respuesta)
from multiagente.agentes import HERRAMIENTAS_PERMITIDAS, HerramientaFaltanteError, filtrar_herramientas
from multiagente.estado import DecisionIncidencia
from multiagente.supervisor import AGENTE_POR_RUTA, atender_multiagente, crear_sistema

MODELO_POR_DEFECTO = "google_genai:gemini-3.5-flash-lite"


# --------------------------------------------------------------------------- --herramientas
def mostrar_herramientas_por_agente(herramientas) -> bool:
    """Mínimo privilegio: qué recibe cada agente. No crea modelos ni los llama."""
    print("\nHerramientas por agente (lista explícita de permitidas):")
    print("  supervisor   → (ninguna: solo clasifica)")
    try:
        for agente in HERRAMIENTAS_PERMITIDAS:
            nombres = []
            for h in filtrar_herramientas(herramientas, agente):
                nombres.append(h.name + (" [MODIFICA DATOS · aprobación humana]"
                                         if h.name == HERRAMIENTA_CON_EFECTO else ""))
            print(f"  {agente:<12} → {', '.join(nombres)}")
    except HerramientaFaltanteError as e:
        print(f"\nERROR: {e}", file=sys.stderr)
        return False
    return True


# --------------------------------------------------------------------------- traza de un turno
def sin_salida_estructurada(mensajes: list) -> list:
    """Quita de la traza la llamada DecisionIncidencia y su ToolMessage («Returning structured
    response…»): no son herramientas del servidor y mostrar_traza los imprimiría como error.
    La decisión se muestra aparte como «→ decisión estructurada»."""
    esquema = DecisionIncidencia.__name__
    limpios = []
    for m in mensajes:
        if isinstance(m, ToolMessage) and m.name == esquema:
            continue
        if isinstance(m, AIMessage) and any(tc["name"] == esquema for tc in m.tool_calls):
            m = m.model_copy(update={"tool_calls": [tc for tc in m.tool_calls if tc["name"] != esquema]})
        limpios.append(m)
    return limpios


async def mostrar_turno(app, hilo: str, r: dict) -> None:
    """Supervisor (ruta y motivo) → agente con sus herramientas → incidencias → escalamiento."""
    destino = r.get("destino")
    if destino:
        print(f"  [supervisor] ruta: {destino} · motivo: {r.get('motivo_clasificacion') or '—'}")
    elif not r.get("cortado"):
        print("  [supervisor] sin ruta válida (clasificación fallida)")

    if destino == "fuera_de_alcance":
        print("  [compuerta] respuesta fija, sin agente ni modelo")
    elif destino in ("consulta", "registro"):
        print(f"  [agente {AGENTE_POR_RUTA[destino]}]")
        mostrar_traza(r["mensajes"])  # herramientas pedidas, resultado del servidor y modelo

    if r.get("decision_incidencia"):  # un solo bloque, llegue desde el supervisor o desde registro
        if r.get("incidencia"):
            print("  [compuerta] el servidor respondió «no corresponde» → agente de incidencias")
        print("  [agente incidencias]")
        estado = (await app.aget_state({"configurable": {"thread_id": hilo}})).values
        mostrar_traza(sin_salida_estructurada(estado.get("mensajes_incidencias") or []))
        d = r["decision_incidencia"]
        print(f"  → decisión estructurada: acción={d['accion']} · motivo: {d['motivo']}"
              + (f" · datos a aclarar: {', '.join(d['datos_a_aclarar'])}" if d.get("datos_a_aclarar") else ""))

    esc = r.get("escalamiento")
    if esc:
        print(f"  ⚠ ESCALADO a revisión humana · agente: {esc.get('agente', '—')} · "
              f"motivo: {esc.get('motivo')} (escalamientos.jsonl)")


def _sin_modelo(e: Exception) -> None:
    print(f"\nNo se pudo crear el modelo «{os.getenv('MODELO', MODELO_POR_DEFECTO)}»: "
          f"{str(e).splitlines()[0][:200] if str(e) else type(e).__name__}\n"
          "Qué hacer: revisar MODELO y GOOGLE_API_KEY en el archivo .env "
          "(o la clave del proveedor elegido). Probar con: python multiagente_consola.py --diagnostico",
          file=sys.stderr)
    sys.exit(1)


# --------------------------------------------------------------------------- principal
async def main(argumentos: list[str]):
    if "--diagnostico" in argumentos:
        await diagnosticar_modelos()
        return

    cliente = MultiServerMCPClient(SERVIDORES)
    herramientas = await cargar_herramientas(cliente)
    if "--herramientas" in argumentos:
        if not mostrar_herramientas_por_agente(herramientas):
            sys.exit(1)
        return

    try:
        modelo, respaldo, nombre = crear_modelo()
        app = crear_sistema(modelo, herramientas, respaldo)
    except HerramientaFaltanteError as e:
        print(f"\nERROR: {e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:  # clave ausente, proveedor no instalado, nombre de modelo inválido
        _sin_modelo(e)
    print(f"Modelo: {nombre}" + (f" (respaldo: {os.getenv('MODELO_RESPALDO')})" if respaldo else ""))
    print("Sistema multiagente: supervisor + agentes de consultas, registro e incidencias.")

    consulta_unica = " ".join(a for a in argumentos if not a.startswith("--"))
    hilo = str(uuid.uuid4())
    if consulta_unica:
        r = await atender_multiagente(app, consulta_unica, hilo, pedir_aprobacion_consola)
        await mostrar_turno(app, hilo, r)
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
            print("(Nueva conversación: el sistema no recuerda la anterior)\n")
            continue
        if not consulta:
            continue
        r = await atender_multiagente(app, consulta, hilo, pedir_aprobacion_consola)
        await mostrar_turno(app, hilo, r)
        print("\nAgente:", texto_respuesta(r["respuesta"]), "\n")
        if r["cortado"]:
            hilo = str(uuid.uuid4())  # tras un corte se empieza limpio


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
