"""Deep Agent de cobranzas y revisión humana local (sin escrituras en Supabase)."""
import asyncio
import logging
import os
import time
from dataclasses import dataclass
from typing import Literal, TypedDict
from uuid import uuid4, UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from deepagents import create_deep_agent
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command, interrupt
from agente_alquileres import SERVIDORES, cargar_herramientas, crear_modelo, texto_respuesta

router = APIRouter(prefix='/api', tags=['Deep Agent y revisión humana'])
log = logging.getLogger(__name__)
SOLO_LECTURA = {'consultar_cargo', 'listar_cargos_pendientes', 'buscar_pago'}
PROMPT = '''Eres el Deep Agent de análisis de cobranzas de AlquiGest AI.
Planifica el trabajo con write_todos para análisis de varios pasos. Consulta herramientas de lectura
para datos autorizados del proyecto; si faltan datos, dilo. No inventes importes ni registros.
Puedes usar tu espacio virtual de trabajo para organizar resultados. Nunca solicites secretos ni
accedas a archivos reales. Elabora un informe breve en español: hallazgos, datos revisados,
limitaciones, pasos recomendados y prioridad. Si hay una incidencia, explica qué aclarar.
No confirmes pagos, no cambies saldos, no envíes mensajes. El informe se somete a revisión humana
fuera del agente antes de marcarse como aceptado. No confundas recomendaciones con acciones ejecutadas.
Si analizas un ejemplo ficticio, identifícalo claramente. Limita el análisis a cobranzas y alquileres.'''

class Estado(TypedDict, total=False):
    solicitud: str
    informe: str
    decision: str

class Solicitud(BaseModel):
    mensaje: str = Field(min_length=1, max_length=1500)

class Revision(BaseModel):
    revision_id: UUID
    decision: Literal['aprobar','rechazar']

@dataclass
class Pendiente:
    grafo: object
    config: dict
    creado: float
    lock: asyncio.Lock

pendientes: dict[str, Pendiente] = {}
slots = asyncio.Semaphore(2)

async def construir():
    herramientas = await cargar_herramientas(MultiServerMCPClient(SERVIDORES), mostrar=False)
    lectura = [t for t in herramientas if t.name in SOLO_LECTURA]
    if {t.name for t in lectura} != SOLO_LECTURA:
        raise RuntimeError('No están disponibles todas las herramientas MCP de lectura')
    modelo, _, nombre = crear_modelo()
    # Backend virtual por defecto: no FilesystemBackend, shell ni herramientas de pago.
    agente = create_deep_agent(model=modelo, tools=lectura, system_prompt=PROMPT)

    async def analizar(estado: Estado):
        r = await agente.ainvoke({'messages': [{'role':'user','content':estado['solicitud']}]},
                                  config={'recursion_limit': 36, 'run_name':'DeepAgent_Cobranzas'})
        ultimo = next((m for m in reversed(r.get('messages', [])) if m.type == 'ai' and m.content and not getattr(m,'tool_calls',None)), None)
        if ultimo is None:
            raise RuntimeError('El agente no produjo un informe final')
        informe = texto_respuesta(ultimo.content).strip()
        if not informe:
            raise RuntimeError('Informe vacío')
        return {'informe':informe}

    def revision_humana(estado: Estado):
        # La ejecución se pausa aquí y solo continúa con Command(resume=...).
        decision = interrupt({'informe': estado['informe'], 'alcance':'Revisión de informe; no registra pagos'})
        if decision not in ('aprobar','rechazar'):
            raise ValueError('Decisión inválida')
        return {'decision':decision}

    g = StateGraph(Estado)
    g.add_node('analizar_cobranzas', analizar)
    g.add_node('revision_humana', revision_humana)
    g.add_edge(START, 'analizar_cobranzas')
    g.add_edge('analizar_cobranzas','revision_humana')
    g.add_edge('revision_humana',END)
    return g.compile(checkpointer=InMemorySaver()), nombre

@router.get('/observabilidad')
def observabilidad():
    return {'tracing_configurado': os.getenv('LANGSMITH_TRACING','').lower() in ('true','1') and bool(os.getenv('LANGSMITH_API_KEY')),
            'proyecto':os.getenv('LANGSMITH_PROJECT','default'), 'url':'https://smith.langchain.com/'}

@router.post('/deep/analizar')
async def analizar_caso(datos: Solicitud):
    solicitud = datos.mensaje.strip()
    if not solicitud:
        raise HTTPException(422,'Escribe una solicitud de análisis.')
    async with slots:
        ahora = time.monotonic()
        for k,p in list(pendientes.items()):
            if ahora-p.creado > 1800 and not p.lock.locked():
                pendientes.pop(k,None)
        if len(pendientes)>=12:
            raise HTTPException(429,'Hay demasiadas revisiones pendientes. Finaliza una o espera su caducidad.')
        try:
            grafo, nombre = await construir()
            clave = str(uuid4())
            config = {'configurable':{'thread_id':clave},'run_name':'AlquiGest_DeepAgent_HITL','recursion_limit':10}
            r = await asyncio.wait_for(grafo.ainvoke({'solicitud':solicitud},config),180)
            if not r.get('__interrupt__'):
                raise RuntimeError('No se alcanzó la revisión humana')
            informe = r['__interrupt__'][0].value['informe']
            pendientes[clave] = Pendiente(grafo, config, time.monotonic(), asyncio.Lock())
            return {'revision_id':clave,'estado':'pendiente','informe':informe,'modelo':nombre}
        except Exception:
            log.exception('Error en análisis Deep Agent')
            raise HTTPException(502,'No se completó el análisis. Revisa la conexión, el modelo y los logs del contenedor.')

@router.post('/deep/revisar')
async def revisar(datos: Revision):
    clave = str(datos.revision_id)
    p = pendientes.get(clave)
    if not p or time.monotonic()-p.creado>1800:
        raise HTTPException(410,'La revisión expiró o ya fue resuelta. Genera otro análisis.')
    async with p.lock:
        if pendientes.get(clave) is not p:
            raise HTTPException(409,'La revisión ya fue resuelta.')
        # No se acepta texto del informe ni herramientas desde el navegador.
        try:
            r = await asyncio.wait_for(p.grafo.ainvoke(Command(resume=datos.decision),p.config),30)
            if r.get('__interrupt__') or r.get('decision') != datos.decision:
                raise RuntimeError('No se confirmó la decisión')
        except Exception:
            log.exception('Error al reanudar revisión')
            raise HTTPException(502,'No se pudo confirmar la revisión.')
        finally:
            pendientes.pop(clave,None)
        return {'estado':'aprobado' if datos.decision=='aprobar' else 'rechazado',
                'mensaje':'Informe revisado. No se registraron pagos ni se modificaron saldos.'}
