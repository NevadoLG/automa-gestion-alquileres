"""S06 · Estado del grafo y esquemas tipados.

Las opciones fijas se declaran con Literal: el modelo solo puede elegir entre ellas y,
si devuelve otra cosa, la validación falla y el código escala (fail-safe).
Ningún esquema tiene campo de confianza o probabilidad: el framework no produce
confianza calibrada (decisión de diseño de S05/S06, igual que la sección 18 de la Guía).
"""
from __future__ import annotations

from typing import Literal, get_args

from langgraph.graph import MessagesState
from pydantic import BaseModel, Field

# --------------------------------------------------------------------------- opciones fijas
Ruta = Literal["consulta", "registro", "incidencia", "fuera_de_alcance"]
AccionIncidencia = Literal["solicitar_aclaracion", "revision_humana", "rechazar"]

RUTAS: tuple[str, ...] = get_args(Ruta)
ACCIONES_INCIDENCIA: tuple[str, ...] = get_args(AccionIncidencia)


# --------------------------------------------------------------------------- esquemas
class Clasificacion(BaseModel):
    """Decisión del supervisor: a qué agente se entrega la solicitud."""

    ruta: Ruta = Field(description=(
        "consulta: deudas, saldos, cargos o pagos ya registrados (solo lectura). "
        "registro: la persona informa un pago que quiere registrar. "
        "incidencia: un pago que no coincide con el cargo, datos contradictorios o un caso "
        "que requiere criterio humano. "
        "fuera_de_alcance: cualquier tema ajeno a los cobros del alquiler."))
    motivo: str = Field(description="Una frase breve que justifica la ruta elegida.")


class DecisionIncidencia(BaseModel):
    """Recomendación del agente de incidencias (lógica de E3, SIN confianza).

    El código, no el modelo, ejecuta la acción: responde con los datos a aclarar
    o escala a escalamientos.jsonl.
    """

    accion: AccionIncidencia = Field(description=(
        "solicitar_aclaracion: faltan o no coinciden datos que la persona puede corregir. "
        "revision_humana: el caso necesita el criterio de la administradora. "
        "rechazar: el pago no puede aplicarse a ese cargo bajo ninguna lectura razonable."))
    motivo: str = Field(description="Explicación breve basada en los datos del servidor.")
    datos_a_aclarar: list[str] = Field(default_factory=list, description=(
        "Datos concretos que la persona debe confirmar o corregir (vacío si no aplica)."))


# --------------------------------------------------------------------------- estado del grafo
class EstadoMultiagente(MessagesState):
    """messages se comparte con los agentes de consultas y de registro.

    El nodo clasificar reinicia los demás campos en cada turno (decisión I8).
    """

    destino: Ruta | None
    motivo_clasificacion: str | None
    incidencia: dict | None            # resultado del servidor que originó la incidencia
    decision_incidencia: dict | None   # DecisionIncidencia.model_dump()


ESTADO_INICIAL_DEL_TURNO: dict = {
    "destino": None,
    "motivo_clasificacion": None,
    "incidencia": None,
    "decision_incidencia": None,
}
