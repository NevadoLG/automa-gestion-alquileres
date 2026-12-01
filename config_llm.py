"""Configuración efectiva de LLM y límites, sin credenciales en Git."""
import os


def entero(nombre, defecto, minimo, maximo):
    valor = int(os.getenv(nombre, str(defecto)))
    if not minimo <= valor <= maximo:
        raise ValueError(f'{nombre} fuera de los límites permitidos')
    return valor

MODELO = os.getenv('MODELO', 'google_genai:gemini-3.5-flash-lite')
MODELO_RESPALDO = os.getenv('MODELO_RESPALDO') or None
TEMPERATURA = 0.0  # Gemini 3.x puede imponer su muestreo propio.
MAX_LLAMADAS_MODELO = entero('LLM_MAX_LLAMADAS', 8, 1, 8)
MAX_LLAMADAS_HERRAMIENTAS = entero('LLM_MAX_HERRAMIENTAS', 8, 1, 8)
MAX_PASOS_GRAFO = entero('LLM_MAX_PASOS', 80, 10, 80)
TIEMPO_MAXIMO_S = entero('LLM_TIMEOUT_AGENTE', 120, 10, 120)
TIEMPO_MULTIAGENTE_S = entero('LLM_TIMEOUT_MULTIAGENTE', 180, 10, 180)
REINTENTOS_MODELO = entero('LLM_REINTENTOS', 1, 0, 1)
TIEMPO_LLAMADA_MODELO_S = entero('LLM_TIMEOUT_LLAMADA', 40, 5, 40)
