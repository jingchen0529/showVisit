FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml alembic.ini ./
COPY app ./app
COPY server ./server
COPY configs ./configs

RUN mkdir -p /app/data/releases \
    && pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir \
       "fastapi>=0.115.0" "uvicorn[standard]>=0.32.0" "pydantic>=2.10.0" \
       "pydantic-settings>=2.6.0" "sqlalchemy>=2.0.36" "psycopg[binary]>=3.2.0" \
       "alembic>=1.14.0" "pyjwt>=2.9.0" "bcrypt>=4.2.0" "cryptography>=43.0.0" "orjson>=3.10.0" \
       "python-multipart>=0.0.20" \
       "httpx[socks]>=0.28.0" "pyyaml>=6.0.0" "openpyxl>=3.1.0" \
       "chinesecalendar>=1.10.0" "python-dateutil>=2.9.0" "tenacity>=9.0.0" \
       "certifi>=2024.8.30"

EXPOSE 8800

CMD ["uvicorn", "server.main:app", "--host", "0.0.0.0", "--port", "8800"]
