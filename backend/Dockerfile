FROM python:3.11-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY pyproject.toml ./
COPY shiftcover ./shiftcover
COPY evals ./evals
RUN pip install --no-cache-dir .

COPY alembic.ini ./
COPY alembic ./alembic

EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && python -m shiftcover.seed --if-empty && uvicorn shiftcover.api.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
