# ---------------------------------------------------------------------------
# Scrapling Dashboard — Backend
# Base: official Scrapling image (includes browsers + all extras)
# Layer: FastAPI + uvicorn for the REST/WS API
# ---------------------------------------------------------------------------
FROM pyd4vinci/scrapling:latest

WORKDIR /app

# Install API deps (Scrapling is already in the base image)
COPY requirements.txt .
RUN pip install --no-cache-dir --break-system-packages -r requirements.txt

# Install browser deps for StealthyFetcher / DynamicFetcher
RUN scrapling install

COPY app.py .

# Persist scraped results across restarts
VOLUME ["/data/results"]

EXPOSE 8000

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
