FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DB_PATH=/app/data/vessels.sqlite3 \
    DATA_SOURCE=simulator

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY tests ./tests
RUN mkdir -p /app/data && useradd --create-home appuser && chown -R appuser /app
USER appuser

EXPOSE 8000
# Pass AISSTREAM_API_KEY at runtime (docker run -e ...), never bake it into the image.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
