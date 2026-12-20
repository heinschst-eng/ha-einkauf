ARG BUILD_FROM=ghcr.io/home-assistant/base:3.23
FROM ${BUILD_FROM}

RUN apk add --no-cache python3 py3-aiohttp tzdata

COPY app /app
WORKDIR /app
ENV DATA_DIR=/data

CMD ["python3", "-u", "/app/main.py"]
