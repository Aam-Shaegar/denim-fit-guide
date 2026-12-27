FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM python:3.14.6-slim@sha256:7bec7ddcddeff7975d6ba9b4be7dd6f6b2f55e7491539145e2978f7f97ce9144 AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH=/app/.venv/bin:$PATH HOME=/tmp
WORKDIR /app

FROM base AS packages
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv UV_CACHE_DIR=/root/.cache/uv UV_LINK_MODE=copy UV_HTTP_TIMEOUT=300 uv sync --frozen --no-python-downloads --no-dev

FROM packages AS model_packages
RUN --mount=type=cache,target=/root/.cache/uv UV_CACHE_DIR=/root/.cache/uv UV_LINK_MODE=copy UV_HTTP_TIMEOUT=300 uv sync --frozen --no-python-downloads --no-dev --extra model --no-install-package matplotlib --no-install-package pillow
RUN python -c "from importlib.util import find_spec; from catboost import CatBoostClassifier; assert find_spec('PIL') is None and find_spec('matplotlib') is None"

FROM node:26.3.1-slim@sha256:f9b8bd6c62fcd007c08ce2bb2907485b624b968fd76094445822e0ec14002cf0 AS web_packages
WORKDIR /client
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --ignore-scripts
COPY web web
COPY tsconfig.json ./
COPY tools/build.mjs tools/
RUN npm run build

FROM base AS api
COPY --from=packages /app/.venv .venv
COPY fit fit
COPY migrations migrations
COPY --from=web_packages /client/dist/public dist/public
COPY --from=web_packages /client/dist/office dist/office
COPY ops/__init__.py ops/worker.py ops/node.py ops/tenant.py ops/office.py ops/privileges.py ops/migrate.py ops/billing.py ops/rollout.py ops/
USER 10001:10001
CMD ["python","-m","uvicorn","fit.factory:app","--factory","--host","0.0.0.0","--port","8080","--no-access-log"]

FROM base AS inference
COPY --from=model_packages /app/.venv .venv
COPY fit/__init__.py fit/
COPY fit/domain fit/domain
COPY ml/__init__.py ml/scoring.py ml/server.py ml/
USER 10002:10002
CMD ["python","-m","uvicorn","ml.server:app","--factory","--host","0.0.0.0","--port","8090","--no-access-log"]

FROM base AS training
ARG TF_CODE_VERSION
ENV TF_CODE_VERSION=${TF_CODE_VERSION}
COPY --from=model_packages /app/.venv .venv
COPY fit fit
COPY ml ml
COPY uv.lock ./
COPY ops/__init__.py ops/artifacts.py ops/weekly.py ops/
USER 10003:10003
CMD ["python","-m","ml.train","--out","/output/bundle"]

FROM scratch AS client
COPY --from=web_packages /client/dist/client/ /
