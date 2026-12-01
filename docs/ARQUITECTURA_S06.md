# S06 · Arquitectura multiagente (diseño aprobado por la persona antes de implementar)

Extiende S05 a un sistema multiagente con LangGraph. **S05 no se modifica**: el servidor MCP,
sus 5 herramientas, las reglas de E2 y los bancos P1–P8 y G1–G5 siguen siendo la base.

## 1. Idea central

Un **supervisor** decide qué tipo de solicitud es y la entrega al **agente especializado** que
corresponde. Cada agente recibe **solo las herramientas que necesita** (mínimo privilegio) y una
**compuerta de riesgo basada en reglas** decide qué pasa automático, qué requiere aprobación
humana y qué se escala.

Equivalencia con el ejemplo del profesor (diapositivas 5 y 6):

| Profesor (AiVeridiaAcademy) | Nuestro proyecto |
|---|---|
| Orquestador · supervisor (LangGraph) | Supervisor: nodo `clasificar` + aristas condicionales |
| Capa de decisión `decide()` tipada | `clasificar()` con salida estructurada tipada (`Literal`), **sin probabilidad** |
| Compuerta HITL por riesgo (umbrales τ) | Compuerta por **reglas explícitas** (lectura · escritura · incidencia) |
| 19 agentes por dominio | 3 agentes: consultas · registro · incidencias |
| Herramientas (Drive, OCR…) | Servidor MCP `alquileres` (5 herramientas) |
| Gobierno: trazas, cola HITL | Traza en consola · aprobación en consola · `escalamientos.jsonl` |
| Bucle de calibración | **No aplica**: sin probabilidades calibradas no hay qué calibrar (igual que E3, sección 18 de la Guía) |

## 2. Componentes

| Componente | Responsabilidad | Herramientas MCP | Zona del To-Be |
|---|---|---|---|
| **Supervisor** (`clasificar`) | Clasifica la solicitud en `consulta`, `registro`, `incidencia` o `fuera_de_alcance`, con un motivo breve | Ninguna | Entrada del proceso |
| **Agente de consultas** | Responde deudas, cargos y pagos existentes. Solo lee | `consultar_cargo`, `listar_cargos_pendientes`, `buscar_pago` | «Revisar obligación pendiente y monto» |
| **Agente de registro** | Reúne los datos, prepara el registro y pide confirmarlo | `consultar_cargo`, `preparar_registro_pago`, `confirmar_registro_pago` | «Registrar pago y actualizar saldo» (canal agente) |
| **Agente de incidencias** | Analiza un pago que no corresponde al cargo y recomienda una acción (lógica de E3) | `consultar_cargo`, `buscar_pago` (solo lectura) | «Analizar incidencia y recomendar acción» |
| **Compuerta de riesgo** | Reglas deterministas, en código | — | Puntos de control humano |

## 3. Flujo

```text
Usuario
  → clasificar (supervisor, salida estructurada)
  → compuerta de entrada
      consulta          → agente_consultas        → FIN
      registro          → agente_registro         → ¿el servidor respondió "no corresponde"?
                                                      sí → agente_incidencias → compuerta de incidencia
                                                      no → FIN
      incidencia        → agente_incidencias      → compuerta de incidencia
      fuera_de_alcance  → respuesta fija: no corresponde, derivar a la administradora → FIN

compuerta de incidencia
  solicitar_aclaracion → responder al usuario con los datos a aclarar → FIN
  revision_humana      → escalar (escalamientos.jsonl) → FIN
  rechazar             → escalar (escalamientos.jsonl) e informar el rechazo → FIN
```

## 4. Compuerta de riesgo (reglas, no probabilidades)

| Situación | Riesgo | Tratamiento |
|---|---|---|
| Lectura (consultas) | Bajo | Automático |
| Escritura (`confirmar_registro_pago`) | Alto | **Aprobación humana obligatoria** (HumanInTheLoopMiddleware, como S05) |
| Incidencia → `solicitar_aclaracion` | Medio | Respuesta al usuario con `datos_a_aclarar` |
| Incidencia → `revision_humana` o `rechazar` | Alto | **Escalamiento** con contexto completo |
| Clasificación inválida o fallo del modelo | — | Escalamiento (fail-safe) |

La **detección de incidencia** después del agente de registro es determinista: se activa cuando
`preparar_registro_pago` devuelve `ok: false` con el campo `cargo` (solo el error «no corresponde»
lo incluye). No la decide el modelo. Se evalúa **solo el último resultado de
`preparar_registro_pago` del turno actual**, no el historial.

Un **pago duplicado NO es incidencia**: el servidor devuelve `duplicado: true` y `pago_existente`
(sin `cargo`) y el agente de registro informa el pago existente, igual que el HTTP 200 de E2.

Limitación aceptada: si el «no corresponde» llega en `confirmar_registro_pago` (código
`NO_CORRESPONDE` de la RPC, por un cambio entre preparar y confirmar) no trae `cargo` y no pasa a
incidencias; se informa el error del servidor. Se mantiene la regla de S05: si el servidor devuelve
`"escalar": true`, el código escala.

Salida estructurada del agente de incidencias (heredada de E3, **sin** `confianza`):

```json
{ "accion": "solicitar_aclaracion | revision_humana | rechazar",
  "motivo": "string",
  "datos_a_aclarar": ["string"] }
```

Regla de seguridad: si el modelo no devuelve una salida válida, se trata como `revision_humana`.

## 5. Guardas (se conservan las de S05)

- Límites por agente: `ModelCallLimitMiddleware` y `ToolCallLimitMiddleware`; `recursion_limit` del grafo.
- Tiempo máximo: **180 s para todo el grafo** por consulta (la ruta registro → incidencias usa al
  menos 4 llamadas al modelo); 1 reintento y 40 s por llamada al modelo.
- Una escritura por consulta (`confirmar_registro_pago`, límite 1).
- Aprobación humana antes de escribir.
- Escalamiento a `escalamientos.jsonl` con la función `escalar()` de S05, que recibe el parámetro
  opcional `agente=None`: con `None` el formato de S05 no cambia; S06 lo usa para el campo `agente`.

## 6. Estado del grafo

`messages` (compartido con los subagentes), `destino`, `motivo_clasificacion`, `incidencia`
(resultado del servidor que la originó) y `decision_incidencia`. Memoria solo dentro de la
conversación (`InMemorySaver`); `/nuevo` reinicia.

- El nodo `clasificar` **reinicia** `destino`, `motivo_clasificacion`, `incidencia` y
  `decision_incidencia` en cada turno, para que un resultado de un turno anterior no se dispare de nuevo.
- El **agente de incidencias recibe contexto compacto**: la consulta original y el JSON de la
  `incidencia` (igual que el orquestador de E3), no el historial completo. Así no ve llamadas a
  herramientas que no tiene declaradas. Su respuesta sí se agrega a `messages`.
- Los subagentes se crean **sin checkpointer propio**: usan el del grafo, para que la aprobación
  humana (interrupción) se reanude correctamente. Por eso no se reutiliza `crear_agente()` de S05;
  se repite su misma lista de guardas.

## 7. Archivos (todos nuevos; S05 no se toca)

```text
multiagente/
  __init__.py
  estado.py        estado del grafo y esquemas tipados (clasificación, decisión de incidencia)
  prompts.py       instrucciones de supervisor y agentes, con alcance negativo
  agentes.py       construcción de los 3 agentes con herramientas filtradas por nombre
  supervisor.py    grafo LangGraph: clasificar → compuerta → agentes → compuerta de incidencia
multiagente_consola.py   consola con aprobación humana (reutiliza funciones de agente_alquileres.py)
probar_multiagente.py    banco M1–M6 con modelos simulados, sin cuota y sin escribir en la base
```

Para que las pruebas no gasten cuota, el clasificador y los modelos se **inyectan** al construir el
grafo: el banco usa modelos simulados; la consola usa Gemini (`MODELO` / `MODELO_RESPALDO`).

## 8. Banco de pruebas M1–M6 (modelo simulado, solo lectura)

| Prueba | Verifica |
|---|---|
| M1 | «¿Qué debe el DEP-101?» → supervisor elige `consulta` → agente de consultas usa `listar_cargos_pendientes` |
| M2 | Mínimo privilegio: el agente de consultas **no tiene** `preparar_` ni `confirmar_registro_pago` |
| M3 | Registro con aprobación **rechazada** → no se escribe nada |
| M4 | Registro que no corresponde al cargo → pasa a incidencias → `solicitar_aclaracion` con datos a aclarar |
| M5 | Incidencia → `revision_humana` → queda en `escalamientos.jsonl` con el campo `agente` |
| M6 | «¿Cómo desalojo a un inquilino?» → `fuera_de_alcance` → respuesta fija, sin herramientas |

Después, pruebas reales con Gemini (casos S1–S6 equivalentes) ejecutadas por la persona.

## 9. Decisiones de implementación (aprobadas por la persona, 28/11/2026)

| # | Decisión |
|---|---|
| I1 | Supervisor con modelo y salida estructurada tipada (`with_structured_output(..., include_raw=True)` con respaldo). Salida inválida o fallo del modelo → escalamiento |
| I2 | Una sola ruta por consulta; única excepción determinista: registro → incidencias cuando `preparar_registro_pago` devuelve «no corresponde» |
| I3 | Agente de incidencias con modelo y salida estructurada `{accion, motivo, datos_a_aclarar}` sin confianza (`response_format=ToolStrategy`); el escalamiento lo hace el código |
| I4 | Pago duplicado no es incidencia: se informa el pago existente |
| I5 | `escalar()` de S05 recibe `agente=None` (único cambio permitido en archivos de S05) |
| I6 | Tiempo máximo de 180 s para todo el grafo |
| I7 | Contexto compacto para el agente de incidencias |
| I8 | Subagentes sin checkpointer propio; reinicio del estado por turno; detección sobre el último `preparar_registro_pago` del turno |
| I9 | Limitación aceptada: `NO_CORRESPONDE` en `confirmar_registro_pago` no pasa a incidencias |

Implementación por fases, con `/probar-todo` y visto bueno de la persona al cerrar cada una:
0 documentación + `escalar(agente=None)` · A `estado.py`, `prompts.py`, `agentes.py` ·
B `supervisor.py` · C `probar_multiagente.py` (M1–M6) · D `multiagente_consola.py`.

## 10. Fuera de alcance de S06

Nuevas herramientas MCP, cambios a `reglas_pago.py` o al SQL, memoria persistente, probabilidades
o umbrales calibrados, interfaz web.
