FROM python:3.12-slim

WORKDIR /app
COPY app ./app
COPY run.py ./

ENV SONARIS_LISTEN_DB=/data/listen.sqlite3
ENV SONARIS_LISTEN_HOST=0.0.0.0
ENV SONARIS_LISTEN_PORT=8765
ENV PYTHONUNBUFFERED=1
VOLUME ["/data"]
EXPOSE 8765

# El arranque aplica las migraciones pendientes.
CMD ["python", "run.py"]
