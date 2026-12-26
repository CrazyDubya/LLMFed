# The web app is built first, then served by the API from web-ui/dist.
FROM node:24-slim AS web

WORKDIR /web
COPY web-ui/package.json web-ui/package-lock.json ./
RUN npm ci
COPY web-ui/ ./
RUN npm run build

FROM python:3.12-slim

WORKDIR /app

# Install system dependencies for psycopg2
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev gcc && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
COPY --from=web /web/dist ./web-ui/dist

# Make entrypoint script executable
RUN chmod +x docker-entrypoint.sh

EXPOSE 8091

ENTRYPOINT ["./docker-entrypoint.sh"]
