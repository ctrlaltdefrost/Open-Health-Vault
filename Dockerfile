FROM python:3.12-slim

WORKDIR /app
COPY vault.py /app/vault.py
COPY web/dist/app.html /app/web/dist/app.html
COPY examples /app/examples

ENV HEALTH_VAULT_HOME=/data
ENV HEALTH_VAULT_HOST=0.0.0.0
ENV HEALTH_VAULT_PORT=8765

VOLUME ["/data", "/inbox"]
EXPOSE 8765

CMD ["python3", "/app/vault.py", "serve", "--host", "0.0.0.0", "--port", "8765"]
