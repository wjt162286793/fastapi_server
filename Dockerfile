FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv
COPY requirements-runtime.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    --mount=type=bind,source=wheelhouse,target=/wheels \
    set -eu; if ls /wheels/*.whl >/dev/null 2>&1; then \
      python -m pip install --no-index --find-links=/wheels -r requirements-runtime.txt; \
    else python -m pip install --timeout 90 -r requirements-runtime.txt; fi
RUN useradd --uid 10001 --create-home api && mkdir -p public/uploadFile && chown api:api public/uploadFile
COPY app/ app/
COPY public/html/ public/html/
COPY public/stylesheets/ public/stylesheets/
USER api
EXPOSE 8051
CMD ["sh", "-ec", "python -m app.migrate && exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8051"]
