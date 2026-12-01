# AlquiGest AI

**Plataforma inteligente para la gestión y el control de cobros asociados al arrendamiento de inmuebles.**

![Python](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-API-009688?logo=fastapi&logoColor=white)
![LangChain](https://img.shields.io/badge/LangChain-Agentes-1C3C3C?logo=langchain&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![Supabase](https://img.shields.io/badge/Supabase-Datos-3FCF8E?logo=supabase&logoColor=white)

Proyecto académico de **Automatización Inteligente de Procesos**. Integra automatización determinista, agentes de inteligencia artificial, herramientas MCP, revisión humana y una aplicación web con arquitectura multitenant de ejecución local.

## Contenido

- [Descripción y alcance](#descripción-y-alcance)
- [Arquitectura](#arquitectura)
- [Módulos de la plataforma](#módulos-de-la-plataforma)
- [Agentes y configuración LLM](#agentes-y-configuración-llm)
- [Automatización del proceso](#automatización-del-proceso)
- [Instalación y ejecución](#instalación-y-ejecución)
- [Pruebas y evidencias](#pruebas-y-evidencias)
- [Estructura del repositorio](#estructura-del-repositorio)
- [Seguridad y limitaciones](#seguridad-y-limitaciones)

## Descripción y alcance

El proyecto busca reducir el trabajo manual de revisar comprobantes, consultar deudas, comprobar la correspondencia de los pagos y atender incidencias de cobranza. Parte del modelado BPMN del proceso actual (AS-IS) y de la propuesta automatizada (TO-BE), seleccionando el subproceso de validación y registro de pagos para su implementación progresiva.

AlquiGest AI permite que el operador consulte información de alquileres en lenguaje natural, revise obligaciones pendientes, prevalide pagos y analice inconsistencias con asistencia de IA. Las reglas de negocio son deterministas: el LLM no sustituye los controles de integridad de la base de datos.

La aplicación se ejecuta localmente con Docker Compose. AWS constituye una **propuesta de despliegue**, no una infraestructura contratada ni desplegada.

## Arquitectura

### Propuesta de despliegue en AWS

![Diagrama de arquitectura AWS de AlquiGest AI](docs/arquitectura-aws.png)

El esquema representa la infraestructura objetivo: Amazon Cognito para identidad, CloudFront y S3 para la distribución del frontend, Application Load Balancer para acceso a la API y ECS/Fargate para ejecutar los servicios en contenedores. Supabase, Gemini y LangSmith permanecen como servicios externos.

**Precisiones del esquema conceptual:** en una implementación AWS, CloudFront puede distribuir el frontend desde S3 y dirigir las llamadas de API al ALB mediante un origen separado; Cognito gestiona la identidad, no actúa como un proxy obligatorio de todas las solicitudes. Las respuestas de Supabase retornan a la aplicación a través de MCP o de la API. El Deep Agent es un módulo separado del supervisor LangGraph. La aprobación web actual corresponde a informes, no al registro efectivo de pagos. Ninguno de los servicios AWS del dibujo se ha desplegado.

### Arquitectura que se ejecuta localmente

```mermaid
flowchart LR
    U[Operador web] --> G[Gateway FastAPI<br/>Landing y autenticación]
    G --> A[Organización principal<br/>FastAPI]
    G --> B[Organización de práctica<br/>FastAPI]
    A --> GA[LangGraph y Deep Agent]
    B --> GB[LangGraph y Deep Agent]
    GA --> HA[HITL: revisión de informe]
    GB --> HB[HITL: revisión de informe]
    GA --> MA[MCP principal]
    GB --> MB[MCP de práctica]
    MA --> S[(Supabase)]
    MB --> F[(Datos ficticios locales)]
    A --> S
    B --> F
    A --> N[n8n E2 y E3 de práctica]
    B --> N
    GA --> L[Gemini API]
    GB --> L
    N --> L
    GA -. Trazas .-> LS[LangSmith]
```

El gateway es el único contenedor con puerto publicado al host (`127.0.0.1:8000`). Los dos runtimes mantienen procesos, redes Docker, memoria conversacional y revisiones independientes. El gateway selecciona la instancia según la sesión autenticada, no según un identificador arbitrario enviado por el navegador.

| Servicio Compose | Contenedor | Responsabilidad |
|---|---|---|
| `gateway` | `alquigest-gateway` | Landing, autenticación, sesión y enrutamiento |
| `alquigest` | `alquigest-ai` | Organización principal; consultas a Supabase |
| `alquigest-b` | `alquigest-ai-tenant-b` | Organización de práctica; adaptador de datos ficticios |

Esta variante multitenant aplica aislamiento por instancia (*silo*). El segundo espacio no utiliza un segundo proyecto Supabase; emplea un conjunto local de datos de solo lectura. Ambos pueden utilizar Gemini y los workflows de práctica de n8n, sin compartir datos de clientes mediante estos workflows.

## Módulos de la plataforma

| Módulo | Funcionalidad |
|---|---|
| Landing page | Presentación de la solución y acceso a la plataforma |
| Acceso multitenant | Autenticación por organización y cambio de espacio de trabajo |
| Panel principal | Navegación guiada hacia las funciones de cobranza |
| Asistente inteligente | Consultas conversacionales de cargos y pagos con memoria temporal |
| Cartera y movimientos | Consulta de cargos pendientes y búsqueda por referencia de pago |
| Validación de pagos | Prevalidación de contrato, correspondencia, saldo e idempotencia; sin registro web |
| Automatización n8n | Ejecución de escenarios de pago completo, parcial, duplicado e incidencia con datos ficticios |
| Análisis avanzado | Deep Agent que consulta información y elabora recomendaciones para revisión humana |
| Configuración de agentes | Visualización de modelos, límites y permisos configurados |
| Observabilidad | Estado de configuración y acceso a LangSmith |

### Ejemplos de uso

- «Hola, ¿qué puedes hacer?»
- «Dame el listado de cargos pendientes».
- «¿Cuánto debe el departamento 101?»
- «Analiza los cargos pendientes del DEP-101 y recomienda qué revisar» (módulo de análisis avanzado).

El listado conversacional está limitado a 50 cargos por consulta. La disponibilidad y los resultados de las consultas dependen de las herramientas y de los datos autorizados del espacio elegido.

## Agentes y configuración LLM

### Sistema multiagente

El supervisor LangGraph clasifica la intención y selecciona uno de los tres agentes especializados. Las reglas deterministas del servidor pueden redirigir un caso al agente de incidencias.

| Componente | Función | Permisos y controles |
|---|---|---|
| Supervisor | Clasificar y enrutar solicitudes | No registra pagos directamente |
| Agente de consultas | Consultar cargos, saldos y pagos | Herramientas de lectura |
| Agente de registro | Preparar y confirmar un registro | Confirmación sujeta a HITL; escritura deshabilitada en el chat web |
| Agente de incidencias | Analizar inconsistencias y recomendar acciones | Lectura, salida estructurada y escalamiento |
| Deep Agent de cobranzas | Planificar análisis, consultar datos y elaborar informes | Herramientas MCP de lectura; revisión humana antes de aceptar el informe |

El análisis avanzado utiliza la librería `deepagents` y `create_deep_agent`. Es un componente independiente de los tres agentes especializados del supervisor. No se le conceden herramientas de escritura de pagos ni acceso al sistema de archivos real.

### Human-in-the-Loop (HITL)

- **Registro en el código original de consola:** `HumanInTheLoopMiddleware` interrumpe el grafo antes de `confirmar_registro_pago`. La escritura requiere aprobación humana y un testigo emitido por el servidor.
- **Análisis desde la web:** el Deep Agent genera un informe y el grafo de revisión se detiene mediante `interrupt()`. El operador aprueba o rechaza; `Command(resume=...)` continúa la ejecución usando el checkpoint. La decisión no registra pagos ni modifica saldos.

Los checkpoints, conversaciones y revisiones web se conservan temporalmente en memoria; no constituyen un historial de auditoría persistente.

### Configuración de modelos

La configuración se centraliza en `config_llm.py`, las variables de entorno y los prompts versionados en `multiagente/`. Los valores de referencia del proyecto son:

| Parámetro | Valor de referencia |
|---|---|
| Modelo principal | `google_genai:gemini-3.5-flash-lite` |
| Modelo de respaldo | `google_genai:gemini-3.6-flash` (si está configurado) |
| Temperatura solicitada | 0.0, sujeta al comportamiento del proveedor |
| Límite de llamadas al modelo | 8 |
| Límite de llamadas a herramientas | 8 |
| Límite de pasos del grafo | 80 |
| Timeout de llamada al modelo | 40 s |
| Timeout multiagente | 180 s |
| Reintentos del modelo | 1 |

Estos valores corresponden al runtime convencional; el análisis Deep Agent tiene límites propios de ejecución y recursión. El identificador de Gemini debe corresponder a un modelo habilitado en la cuenta del operador. No se publican claves API.

### Servidor MCP

La aplicación inicia el servidor MCP como subproceso Python mediante transporte `stdio`. Las herramientas encapsulan las operaciones y reglas de negocio:

| Herramienta | Descripción |
|---|---|
| `consultar_cargo` | Recuperar información y saldo de un cargo |
| `listar_cargos_pendientes` | Listar obligaciones, por unidad o según el alcance autorizado |
| `buscar_pago` | Buscar un pago existente |
| `preparar_registro_pago` | Validar una solicitud y preparar un resumen con testigo |
| `confirmar_registro_pago` | Confirmar el registro autorizado mediante la función transaccional |

Recurso MCP: `alquileres://reglas-pago`.

## Automatización del proceso

El BPMN TO-BE distingue las decisiones basadas en reglas, las tareas asistidas por agentes y los puntos de intervención humana.

| Etapa | Implementación |
|---|---|
| Consulta de obligaciones | Agente de consultas + MCP |
| Validación de contrato, normalización y duplicados | n8n E2 / reglas de negocio Python |
| Correspondencia del pago y saldo | n8n / servidor MCP |
| Registro y actualización de saldo | Flujo original E2 o servidor MCP; control de aprobación en el canal agente |
| Análisis de incidencias | n8n E3 y agente de incidencias |
| Aclaración, rechazo o revisión | Decisión estructurada y operador humano |

**E2:** automatización determinista con contrato de entrada, clave de idempotencia SHA-256, comprobación de correspondencia, tratamiento de pagos completos y parciales, y cola de fallidos.

**E3:** amplía E2 con un orquestador y subagentes para analizar inconsistencias y recomendar una acción. La IA no reemplaza las reglas de validación.

Los workflows originales se conservan separados. La integración web invoca copias de práctica que sustituyen las llamadas HTTP hacia Supabase por respuestas sintéticas. De esta forma se ejecuta la lógica de n8n y, cuando corresponde, Gemini, sin registrar pagos reales. La prevalidación de la plataforma sí puede consultar los datos configurados de la organización principal.

## Instalación y ejecución

### Requisitos

- Git, Docker Desktop y Docker Compose.
- Python 3.14 para los scripts locales (la imagen de aplicación usa `python:3.14-slim`).
- Node.js 24 y n8n para ejecutar los workflows localmente.
- Acceso autorizado a Supabase y Google Gemini. LangSmith es opcional para la ejecución y necesario para visualizar trazas externas.

### 1. Obtener el repositorio

```powershell
git clone https://github.com/NevadoLG/automa-gestion-alquileres.git
cd automa-gestion-alquileres
```

Si el repositorio es privado, inicia sesión con una cuenta autorizada. Si ya tienes el proyecto en `Semana 11`, utiliza esa carpeta y omite la clonación.

### 2. Configurar el entorno local

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Crea `.env` en la raíz (puedes usar `.env.example` como plantilla si está disponible). Completa los valores con credenciales autorizadas:

```dotenv
SUPABASE_URL=https://TU_PROYECTO.supabase.co
SUPABASE_KEY=
GOOGLE_API_KEY=
MODELO=google_genai:gemini-3.5-flash-lite
MODELO_RESPALDO=google_genai:gemini-3.6-flash
NIVEL_LOG=INFO
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=
LANGSMITH_PROJECT=alquileres-s10
```

Si no utilizarás LangSmith, establece `LANGSMITH_TRACING=false`. Los valores anteriores son ejemplos de configuración, no credenciales.

### 3. Preparar las organizaciones

Si ya existen `.env.tenant-b` y `tenant_auth.json`, conserva esos archivos. En una clonación nueva que ya contiene el gateway, genera ambos archivos privados con el asistente de configuración local:

```powershell
.\.venv\Scripts\python.exe configurar_tenants_local.py
```

Introduce una contraseña distinta de al menos 12 caracteres para cada organización. El asistente crea hashes con sal y una configuración de práctica independiente. No modifica `.env` ni los datos de Supabase. No vuelvas a ejecutar los instaladores históricos de actualización sobre una versión ya integrada.

### 4. Configurar n8n

Inicia la instancia de n8n:

```powershell
n8n.cmd start
```

Entra a <http://localhost:5678>. Si ya tienes las copias de práctica publicadas, no necesitas importarlas otra vez.

Para una instalación nueva, consigue los JSON originales E2/E3 autorizados por el equipo, guárdalos en la raíz como `e2.json` y `e3.json`, y utiliza la función de generación del instalador sin volver a modificar el frontend:

```powershell
.\.venv\Scripts\python.exe -c "from pathlib import Path; import json; from integrar_n8n import generate; p=Path('n8n_demo'); p.mkdir(exist_ok=True); [(p/(f+'-demo.json')).write_text(json.dumps(generate(Path(f+'.json'),f),ensure_ascii=False,indent=2),encoding='utf-8') for f in ('e2','e3')]"
```

Importa `n8n_demo/e2-demo.json` y `n8n_demo/e3-demo.json` como workflows nuevos y asigna la credencial Gemini en E3. Comprueba que el nodo `Entrada sintetica DEMO` precede a la validación y que no existen nodos HTTP Request hacia Supabase en estas copias. Publica únicamente las copias de práctica.

| Workflow | Método y ruta de producción |
|---|---|
| E2 | `POST /webhook/alquigest-demo-e2` |
| E3 | `POST /webhook/alquigest-demo-e3` |

Dentro de Docker, FastAPI accede a n8n mediante `http://host.docker.internal:5678`. La instancia n8n permanece fuera del Compose de la aplicación.

### 5. Ejecutar AlquiGest AI

Con Docker Desktop iniciado:

```powershell
docker compose up --build -d
docker compose ps
```

Abre <http://localhost:8000> e ingresa a una organización desde la landing.

| Dirección | Función |
|---|---|
| `http://localhost:8000/` | Landing page |
| `http://localhost:8000/login` | Acceso por organización |
| `http://localhost:8000/app` | Plataforma autenticada |
| `http://localhost:5678` | Editor de n8n |
| `https://smith.langchain.com/` | Observabilidad LangSmith |

Para revisar registros o detener la aplicación:

```powershell
docker compose logs --tail 100
docker compose down
```

### API principal

Los endpoints de aplicación pasan por el gateway y requieren sesión y contexto de espacio de trabajo. No deben exponerse directamente en internet.

| Método | Endpoint | Uso |
|---|---|---|
| GET | `/api/health` | Estado del backend |
| GET | `/api/tenant` | Organización de la sesión |
| POST | `/api/chat` | Chat conversacional |
| GET | `/api/operaciones/cargos` | Buscar cargos |
| GET | `/api/operaciones/pagos` | Buscar pagos |
| POST | `/api/operaciones/validar` | Prevalidar pago |
| POST | `/api/n8n/e2` y `/api/n8n/e3` | Automatizaciones de práctica |
| GET | `/api/operaciones/llm` | Configuración LLM |
| POST | `/api/deep/analizar` | Generar informe y pausar para revisión |
| POST | `/api/deep/revisar` | Aprobar o rechazar informe |
| GET | `/api/observabilidad` | Estado de configuración de trazas |

## Pruebas y evidencias

Durante la integración inicial se ejecutaron 20 pruebas automatizadas sin habilitar las cuatro pruebas de escritura. También se comprobó el arranque de Docker, el acceso web, la consulta desde el contenedor y la generación de una traza LangSmith. Las evidencias de E2/E3 originales pertenecen a la documentación técnica del equipo; la integración web utiliza escenarios sintéticos.

Para repetir los bancos de pruebas sin la opción de escritura, desde el entorno virtual local:

```powershell
.\.venv\Scripts\python.exe probar_servidor.py
.\.venv\Scripts\python.exe probar_agente.py
.\.venv\Scripts\python.exe probar_multiagente.py
```

No ejecutes las variantes de escritura contra datos compartidos sin autorización. Las pruebas originales no sustituyen una validación integral de las ampliaciones posteriores.

| Verificación final | Resultado esperado |
|---|---|
| Acceso sin sesión | Redirección al login o rechazo de API |
| Consulta conversacional | Respuesta basada en las herramientas autorizadas |
| E2 / E3 desde la web | Resultado comprensible sin escrituras en Supabase |
| Deep Agent | Informe y estado pendiente de revisión |
| HITL | Aprobación o rechazo explícito del informe |
| Cambio de organización | Datos y conversaciones separados |
| LangSmith | Traza del espacio principal, si está habilitado |

### Observabilidad

LangSmith permite inspeccionar los recorridos del grafo, llamadas al modelo, herramientas, latencia, tokens y errores. Para revisar las trazas, entra a [LangSmith](https://smith.langchain.com/) y selecciona el proyecto configurado en `LANGSMITH_PROJECT`. El espacio de práctica tiene el trazado desactivado por defecto.

Como evidencia de la integración inicial, una consulta ficticia registrada en `alquileres-s10` mostró una duración aproximada de 5.10 s, 2,578 tokens y un costo reportado de USD 0.0011. Son métricas de una ejecución concreta, no garantías de rendimiento.

## Estructura del repositorio

```text
automa-gestion-alquileres/
├── api.py                    # API FastAPI
├── chat_api.py               # Chat y memoria temporal
├── operaciones_api.py        # Cartera y prevalidación
├── deep_api.py               # Deep Agent y revisión humana
├── config_llm.py             # Configuración de modelos y límites
├── tenant_gateway.py         # Autenticación y enrutamiento por organización
├── tenant_fixture.py         # Datos de práctica aislados
├── configurar_tenants_local.py # Inicialización privada de una clonación
├── agente_alquileres.py      # Agente LangChain
├── servidor_alquileres.py    # Servidor MCP
├── reglas_pago.py            # Reglas deterministas e idempotencia
├── supabase_rest.py          # Acceso a los datos
├── multiagente/              # Supervisor, agentes, estado y prompts
├── multiagente_consola.py    # Ejecución del sistema por consola
├── probar_servidor.py
├── probar_agente.py
├── probar_multiagente.py
├── integrar_n8n.py           # Generador de copias de práctica
├── web/                     # Landing, panel, estilos y JavaScript
├── docs/                    # Diagramas y documentación
│   ├── arquitectura-aws.png
│   └── MULTITENANT.md
├── Dockerfile
├── compose.yaml
├── requirements.txt
└── README.md
```

Se mantienen además los scripts históricos de actualización cuando han sido versionados por el equipo.

## Seguridad y limitaciones

- Las credenciales de Gemini, Supabase y LangSmith se almacenan fuera del repositorio, así como `.env.tenant-b` y `tenant_auth.json`. El gateway utiliza hashes con sal, sesiones de servidor y un control de contexto de organización.
- El sistema es una implementación local académica: el acceso está limitado al host, no incorpora autenticación individual por usuario ni gestión de roles de producción. Las sesiones y checkpoints en memoria se pierden al reiniciar los procesos.
- El tenant de práctica es de solo lectura y utiliza datos ficticios. LangSmith y las credenciales del proveedor de IA requieren una gestión independiente por organización en un despliegue productivo.
- El chat y el Deep Agent no confirman pagos; la interfaz realiza prevalidación y revisión de informes. Los workflows de práctica no escriben en Supabase. Los flujos originales y el servidor MCP contienen las operaciones de registro, sujetas a sus controles y autorización.
- La propuesta AWS requiere completar el diseño de identidad, TLS, permisos, persistencia, auditoría y configuración de infraestructura antes de una puesta en producción.
- Los temporizadores, avisos automáticos al inquilino y el ciclo completo de regularización del BPMN no forman parte de la implementación web descrita.

## Evolución del proyecto

| Semana | Entregable |
|---|---|
| 1 | Descubrimiento, BPMN AS-IS y línea base |
| 2 | E2: validación y registro determinista con n8n |
| 3 | E3: gestión inteligente de incidencias |
| 5 | Agente LangChain y servidor MCP |
| 6 | Arquitectura multiagente LangGraph |
| 10 | Ecosistema LangChain, HITL y LangSmith |
| Integración final | FastAPI, interfaz web, landing, Deep Agent, Docker y multitenancy; propuesta AWS |

---

**AlquiGest AI** · Proyecto integrador de Automatización Inteligente de Procesos.
