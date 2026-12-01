"""
S10 · Exporta el grafo del supervisor (multiagente/supervisor.py) a Mermaid.

Construye el grafo con MODELOS SIMULADOS que nunca se llaman (sin Gemini) y con las herramientas
reales del servidor MCP solo para crear los agentes (listar herramientas no consulta Supabase).
No ejecuta el grafo: no hay llamadas al modelo ni escrituras.

  python exportar_grafo.py

Genera en docs/s10/:
  grafo.mmd       get_graph().draw_mermaid()             vista del grafo padre
  grafo_xray.mmd  get_graph(xray=True).draw_mermaid()    con los subgrafos de los agentes expandidos
  grafo.png       draw_mermaid_png() (usa el servicio web de Mermaid; si no hay internet, se omite)
"""
import asyncio
from pathlib import Path

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_mcp_adapters.client import MultiServerMCPClient

import agente_alquileres as ag
from multiagente.agentes import crear_agentes
from multiagente.supervisor import construir_grafo, crear_clasificador

SALIDA = Path(__file__).resolve().parent / "docs" / "s10"


class ModeloNoSeLlama(BaseChatModel):
    """Solo sirve para construir el grafo; si alguien lo invoca, falla."""

    @property
    def _llm_type(self):
        return "simulado"

    def bind_tools(self, tools, **kw):
        return self

    def _generate(self, *a, **kw):
        raise AssertionError("exportar_grafo.py no debe llamar al modelo")


async def main():
    herramientas = await ag.cargar_herramientas(MultiServerMCPClient(ag.SERVIDORES), mostrar=False)
    app = construir_grafo(crear_clasificador(ModeloNoSeLlama()),
                          crear_agentes(ModeloNoSeLlama(), herramientas))
    SALIDA.mkdir(parents=True, exist_ok=True)

    grafo = app.get_graph()
    (SALIDA / "grafo.mmd").write_text(grafo.draw_mermaid(), encoding="utf-8")
    (SALIDA / "grafo_xray.mmd").write_text(app.get_graph(xray=True).draw_mermaid(), encoding="utf-8")
    print(f"Guardados: {SALIDA / 'grafo.mmd'} y {SALIDA / 'grafo_xray.mmd'}")

    try:
        (SALIDA / "grafo.png").write_bytes(grafo.draw_mermaid_png())
        print(f"Guardado: {SALIDA / 'grafo.png'}")
    except Exception as e:  # draw_mermaid_png usa por defecto el servicio web mermaid.ink
        print(f"grafo.png omitido ({type(e).__name__}: {str(e).splitlines()[0][:160] if str(e) else ''})")

    print("\nNodos del grafo padre:")
    for nombre in grafo.nodes:
        print(f"  - {nombre}")

    print("\nAristas fijas:")
    for e in grafo.edges:
        if not e.conditional:
            print(f"  {e.source} → {e.target}")

    print("\nAristas condicionales (nodo origen · función que decide → destinos posibles):")
    for origen, ramas in app.builder.branches.items():
        for funcion, rama in ramas.items():
            destinos = sorted({e.target for e in grafo.edges if e.source == origen and e.conditional})
            print(f"  {origen} · {funcion}() → {', '.join(destinos)}")


if __name__ == "__main__":
    asyncio.run(main())
