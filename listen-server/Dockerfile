FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini run.py ./

ENV SONARIS_LISTEN_DB=/data/listen.sqlite3
ENV SONARIS_LISTEN_HOST=0.0.0.0
ENV SONARIS_LISTEN_PORT=8765
VOLUME ["/data"]
EXPOSE 8765

CMD ["sh", "-c", "python -m app.cli migrate && python run.py"]
