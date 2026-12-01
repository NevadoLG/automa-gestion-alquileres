"""S06 · Construcción de los 3 agentes especializados.

Mínimo privilegio: cada agente recibe SOLO las herramientas de su lista explícita de nombres
permitidos (no por exclusión). Si el servidor MCP no expone alguna herramienta esperada,
la construcción falla con un error claro en vez de crear un agente incompleto.

Guardas (las mismas de S05, ver agente_alquileres.crear_agente):
  - los 3 agentes: ModelCallLimitMiddleware y ToolCallLimitMiddleware (8 y 8 por consulta),
    y ModelFallbackMiddleware si hay modelo de respaldo;
  - solo el de registro: límite de 1 llamada a confirmar_registro_pago y HumanInTheLoopMiddleware.

Ningún agente tiene checkpointer propio (decisión I8): usan el del grafo del supervisor,
para que la interrupción de aprobación humana se reanude correctamente.
"""
from __future__ import annotations

from collections.abc import Sequence

from langchain.agents import create_agent
from langchain.agents.middleware import (HumanInTheLoopMiddleware, ModelCallLimitMiddleware,
                                         ModelFallbackMiddleware, ToolCallLimitMiddleware)
from langchain.agents.structured_output import ToolStrategy
from langchain_core.tools import BaseTool

from agente_alquileres import (HERRAMIENTA_CON_EFECTO, MAX_LLAMADAS_HERRAMIENTAS,
                               MAX_LLAMADAS_MODELO)
from multiagente import prompts
from multiagente.estado import DecisionIncidencia

# --------------------------------------------------------------------------- mínimo privilegio
AGENTE_CONSULTAS = "consultas"
AGENTE_REGISTRO = "registro"
AGENTE_INCIDENCIAS = "incidencias"

HERRAMIENTAS_PERMITIDAS: dict[str, tuple[str, ...]] = {
    AGENTE_CONSULTAS: ("consultar_cargo", "listar_cargos_pendientes", "buscar_pago"),
    AGENTE_REGISTRO: ("consultar_cargo", "preparar_registro_pago", HERRAMIENTA_CON_EFECTO),
    AGENTE_INCIDENCIAS: ("consultar_cargo", "buscar_pago"),
}


class HerramientaFaltanteError(RuntimeError):
    """El servidor MCP no expone una herramienta que un agente necesita."""


def filtrar_herramientas(herramientas: Sequence[BaseTool], agente: str) -> list[BaseTool]:
    """Devuelve exactamente las herramientas permitidas para `agente`, en el orden de la lista."""
    if agente not in HERRAMIENTAS_PERMITIDAS:
        raise ValueError(f"Agente desconocido: {agente!r}. "
                         f"Válidos: {', '.join(HERRAMIENTAS_PERMITIDAS)}")
    por_nombre = {h.name: h for h in herramientas}
    permitidas = HERRAMIENTAS_PERMITIDAS[agente]
    faltantes = [n for n in permitidas if n not in por_nombre]
    if faltantes:
        raise HerramientaFaltanteError(
            f"El agente de {agente} necesita {', '.join(faltantes)}, pero el servidor MCP "
            f"'alquileres' no la(s) expone. Disponibles: {', '.join(sorted(por_nombre)) or '(ninguna)'}. "
            "Revisar servidor_alquileres.py; no crear el agente sin sus herramientas.")
    return [por_nombre[n] for n in permitidas]


# --------------------------------------------------------------------------- guardas
def _guardas_base(modelo_respaldo=None) -> list:
    """Guarda 1 de S05: límites de iteración (lanzan excepción -> el grafo escala)."""
    guardas = [
        ModelCallLimitMiddleware(run_limit=MAX_LLAMADAS_MODELO, exit_behavior="error"),
        ToolCallLimitMiddleware(run_limit=MAX_LLAMADAS_HERRAMIENTAS, exit_behavior="error"),
    ]
    if modelo_respaldo is not None:  # mismo patrón principal/respaldo de E3 y S05
        guardas.insert(0, ModelFallbackMiddleware(modelo_respaldo))
    return guardas


def _guardas_escritura() -> list:
    """Solo para el agente de registro: una escritura por consulta y aprobación humana."""
    return [
        ToolCallLimitMiddleware(tool_name=HERRAMIENTA_CON_EFECTO, run_limit=1),
        HumanInTheLoopMiddleware(interrupt_on={HERRAMIENTA_CON_EFECTO: {
            "allowed_decisions": ["approve", "reject"],
            "description": "Registrar un pago y actualizar el saldo del cargo"}}),
    ]


# --------------------------------------------------------------------------- agentes
def crear_agente_consultas(modelo, herramientas, modelo_respaldo=None):
    return create_agent(
        modelo, filtrar_herramientas(herramientas, AGENTE_CONSULTAS),
        system_prompt=prompts.instruccion_consultas(),
        middleware=_guardas_base(modelo_respaldo),
        name=f"agente_{AGENTE_CONSULTAS}")  # sin checkpointer: usa el del grafo


def crear_agente_registro(modelo, herramientas, modelo_respaldo=None):
    return create_agent(
        modelo, filtrar_herramientas(herramientas, AGENTE_REGISTRO),
        system_prompt=prompts.instruccion_registro(),
        middleware=_guardas_base(modelo_respaldo) + _guardas_escritura(),
        name=f"agente_{AGENTE_REGISTRO}")


def crear_agente_incidencias(modelo, herramientas, modelo_respaldo=None):
    # ToolStrategy: la salida estructurada se pide como una llamada a herramienta (compatible
    # con herramientas reales en Gemini). handle_errors=True: si la salida no es válida, se le
    # devuelve el error al modelo para que la corrija; los reintentos están acotados por
    # ModelCallLimitMiddleware (8). Si al final no hay salida válida, el grafo la trata como
    # revision_humana (fail-safe, sección 4).
    return create_agent(
        modelo, filtrar_herramientas(herramientas, AGENTE_INCIDENCIAS),
        system_prompt=prompts.instruccion_incidencias(),
        middleware=_guardas_base(modelo_respaldo),
        response_format=ToolStrategy(DecisionIncidencia, handle_errors=True),
        name=f"agente_{AGENTE_INCIDENCIAS}")


def crear_agentes(modelo, herramientas, modelo_respaldo=None) -> dict:
    """Construye los 3 agentes. El modelo se inyecta (simulado en pruebas, Gemini en consola)."""
    return {
        AGENTE_CONSULTAS: crear_agente_consultas(modelo, herramientas, modelo_respaldo),
        AGENTE_REGISTRO: crear_agente_registro(modelo, herramientas, modelo_respaldo),
        AGENTE_INCIDENCIAS: crear_agente_incidencias(modelo, herramientas, modelo_respaldo),
    }
