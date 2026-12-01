FROM python:3.14-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
ENV TZ=America/Lima

RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY api.py chat_api.py ./
COPY deep_api.py ./
COPY config_llm.py operaciones_api.py ./
COPY agente_alquileres.py .
COPY servidor_alquileres.py .
COPY reglas_pago.py .
COPY supabase_rest.py .

COPY multiagente/ ./multiagente/
COPY tenant_gateway.py tenant_fixture.py ./
COPY web/ ./web/

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000"]