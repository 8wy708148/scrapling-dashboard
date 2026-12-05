ARG SCRAPLING_IMAGE=scrapling:local
FROM ${SCRAPLING_IMAGE}
ENV UV_DEFAULT_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple \
    PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
WORKDIR /app
RUN sed -i 's|deb.debian.org|mirrors.tuna.tsinghua.edu.cn|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get install -y --no-install-recommends xauth \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /tmp/scrapling-dashboard-requirements.txt
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --python /app/.venv/bin/python -r /tmp/scrapling-dashboard-requirements.txt
COPY app.py crawl.py store.py /app/scrapling_dashboard/
EXPOSE 8791
ENTRYPOINT ["xvfb-run", "-a", "/app/.venv/bin/python", "-m", "uvicorn"]
CMD ["scrapling_dashboard.app:app", "--host", "0.0.0.0", "--port", "8791", "--no-proxy-headers", "--no-access-log"]
