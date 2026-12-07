# One image, one process: FastAPI serves both the API and the built web interface.
#
#   docker build -t trustchain-ai .
#   docker run -p 8000:8000 trustchain-ai          then open http://localhost:8000

# --- stage 1: build the web interface ---------------------------------------
FROM node:24-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# --- stage 2: the app --------------------------------------------------------
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY trustchain/ trustchain/
COPY data/cases/ data/cases/
COPY --from=web /web/dist web/dist

# Run the before/after experiment once at build time, so the demo opens with every case
# decided, the feedback chart filled in and the results table present. Takes a few seconds.
RUN python -m trustchain.evaluate --no-readme

# Run as a normal user. The app writes its SQLite file and traces under /app/data.
RUN useradd --create-home --uid 1000 app && chown -R app:app /app
USER app

# Hosts that set PORT (Render, Railway, Fly, Cloud Run) are honoured; otherwise 8000.
EXPOSE 8000
CMD ["sh", "-c", "uvicorn trustchain.api:app --host 0.0.0.0 --port ${PORT:-8000}"]
