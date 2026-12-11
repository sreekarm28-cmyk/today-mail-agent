
FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ backend/
COPY frontend/ frontend/

CMD ["sh", "-c", "exec python -m uvicorn backend.web:app --host 0.0.0.0 --port \"${PORT:-8080}\""]
