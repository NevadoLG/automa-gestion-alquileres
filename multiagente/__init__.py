"""S06 · Sistema multiagente de cobranzas (LangGraph) sobre el servidor MCP de S05.

Módulos:
  estado.py      estado del grafo y esquemas tipados (clasificación, decisión de incidencia)
  prompts.py     instrucciones del supervisor y de los 3 agentes, con alcance negativo
  agentes.py     construcción de los 3 agentes con herramientas filtradas por lista explícita
  supervisor.py  grafo: clasificar → compuerta → agentes → compuerta de incidencia (Fase B)

Diseño aprobado: docs/ARQUITECTURA_S06.md. S05 no se modifica (salvo escalar(agente=None)).
"""
