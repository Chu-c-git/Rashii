# 用 slim 而非 alpine：ortools / numpy 在 alpine(musl) 上常沒有預編譯 wheel
# 釘選修補版本：Python 需 >= 3.13.17（eMudhra 憑證信任問題修補；3.12 無修補版）
FROM python:3.13.17-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.5 /uv /uvx /bin/

# 系統 pip 內附 certifi 憑證庫，一併升級
RUN pip install --no-cache-dir -U pip

# venv 放在 /opt/venv，避免被 docker-compose 掛載的 ./backend:/app 蓋掉
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

WORKDIR /app

# 先只複製依賴描述檔，依賴沒變時可重用 Docker layer cache
COPY pyproject.toml uv.lock* ./
# --locked：與 CI 一致，lock 與 pyproject.toml 不符就失敗
RUN uv sync --locked

COPY . .

EXPOSE 6001
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "6001"]
