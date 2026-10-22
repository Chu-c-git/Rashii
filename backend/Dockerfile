# 用 slim 而非 alpine：ortools / numpy 在 alpine(musl) 上常沒有預編譯 wheel
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.8.0 /uv /uvx /bin/

# venv 放在 /opt/venv，避免被 docker-compose 掛載的 ./backend:/app 蓋掉
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

WORKDIR /app

# 先只複製依賴描述檔，依賴沒變時可重用 Docker layer cache
COPY pyproject.toml uv.lock* ./
RUN uv sync

COPY . .

EXPOSE 6001
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "6001"]
