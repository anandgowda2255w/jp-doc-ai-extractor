FROM node:22-slim AS web
WORKDIR /ui
COPY web/package*.json ./
RUN --mount=type=secret,id=ca if [ -f /run/secrets/ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/ca; fi; npm ci --no-audit
COPY web/ .
RUN npm run build
FROM python:3.12-slim
WORKDIR /srv
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-jpn && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN --mount=type=secret,id=ca if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; pip install --no-cache-dir -r requirements.txt
ARG PADDLE=0
RUN --mount=type=secret,id=ca if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; if [ "$PADDLE" = "1" ]; then pip install --no-cache-dir rapidocr==3.10.1 onnxruntime; fi
COPY app app
COPY samples samples
COPY reports reports
COPY --from=web /ui/dist web/dist
ENV OMP_THREAD_LIMIT=1
# Files keep the permissions they had when copied, which may exclude the app user
RUN chmod -R a+rX app samples reports web/dist && useradd --system --uid 10001 app && mkdir data && chown app data
USER app
CMD ["uvicorn","app.api:app","--host","0.0.0.0","--port","8000"]
