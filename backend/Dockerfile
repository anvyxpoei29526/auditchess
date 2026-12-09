
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Systemwerkzeuge installieren
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    tar \
    && rm -rf /var/lib/apt/lists/*

# Stockfish 19 herunterladen
RUN set -eux; \
    mkdir -p /opt/stockfish; \
    curl -fL \
      "https://github.com/official-stockfish/Stockfish/releases/download/sf_19/stockfish-linux-x86-64-universal.tar.gz" \
      -o /tmp/stockfish.tar.gz; \
    tar -xzf /tmp/stockfish.tar.gz -C /opt/stockfish; \
    rm /tmp/stockfish.tar.gz; \
    ENGINE="$(find /opt/stockfish -type f -name 'stockfish*' -perm /111 | head -n 1)"; \
    test -n "$ENGINE"; \
    ln -s "$ENGINE" /usr/local/bin/stockfish; \
    /usr/local/bin/stockfish --version

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
