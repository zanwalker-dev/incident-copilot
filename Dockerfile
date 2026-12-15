FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

# Usuário sem privilégios; o uid 1000 costuma coincidir com o do host (pasta de estado montada).
RUN useradd --create-home --uid 1000 app && mkdir -p /app/.incident-copilot && chown -R app:app /app
WORKDIR /app
USER app

COPY --chown=app:app pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY --chown=app:app README.md LICENSE ./
COPY --chown=app:app src ./src
RUN uv sync --locked --no-dev

# A configuração não entra na imagem: o compose monta o TOML do host (veja INCIDENT_COPILOT_CONFIG).

ENV PATH="/app/.venv/bin:$PATH"
ENTRYPOINT ["incident-copilot"]
CMD ["--help"]
