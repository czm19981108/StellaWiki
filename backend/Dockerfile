ARG BACKEND_BASE_IMAGE=python:3.13-slim
FROM ${BACKEND_BASE_IMAGE}

ARG PIP_INDEX_URL
ARG PIP_TRUSTED_HOST
ARG INSTALL_RUNTIME_DEPS=true
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

WORKDIR /app
RUN if [ "$INSTALL_RUNTIME_DEPS" = true ]; then \
      apt-get update && apt-get install -y --no-install-recommends git openssh-client tar \
      && rm -rf /var/lib/apt/lists/*; \
    fi
COPY pyproject.toml /app/
COPY src /app/src
RUN if [ "$INSTALL_RUNTIME_DEPS" = true ]; then \
      pip install --no-cache-dir ".[runtime]"; \
    fi

EXPOSE 8000
CMD ["uvicorn", "stellawiki.main:app", "--host", "0.0.0.0", "--port", "8000"]
