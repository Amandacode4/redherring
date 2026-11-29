# RedHerring MCP server, remote (streamable HTTP) mode.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never

# Tesseract OCR for scanned filings (results statements, some transcripts).
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

# Dependencies first (better layer caching), then the project.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY data/demo ./data/demo
COPY data/seed ./data/seed
RUN uv sync --frozen --no-dev

# data/cache is created at runtime; it is ephemeral on most free hosts.
ENV HOST=0.0.0.0 PORT=8000
# Hosted on a 512 MB instance: lighter OCR (measured: first-time Swiggy peak 370 -> 270 MB)
ENV REDHERRING_OCR_DPI=200 REDHERRING_OCR_MAX_PAGES=6
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request,os;urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/health')"
CMD ["uv", "run", "--no-sync", "redherring", "--transport", "http"]
