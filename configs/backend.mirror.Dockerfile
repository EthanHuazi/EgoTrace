FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/backend

RUN sed -i 's|http://deb.debian.org/debian$|https://mirrors.tuna.tsinghua.edu.cn/debian|; s|http://deb.debian.org/debian-security$|https://mirrors.tuna.tsinghua.edu.cn/debian-security https://security.debian.org/debian-security|' /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential \
        ffmpeg \
        libgl1 \
        libglib2.0-0 \
        libgomp1 \
        tini \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/backend

COPY src/backend/pyproject.toml src/backend/README.md src/backend/requirements.txt ./
# The two AMD64 CPU wheels are downloaded and checked against the official PyTorch index.
ARG PIP_INDEX_URL=https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple
RUN --mount=type=bind,from=cpu_wheels,target=/opt/cpu-wheels \
    python -m pip install --upgrade pip setuptools wheel \
    && python -m pip install \
        /opt/cpu-wheels/torch-2.7.1+cpu-cp311-cp311-manylinux_2_28_x86_64.whl \
        /opt/cpu-wheels/torchvision-0.22.1+cpu-cp311-cp311-manylinux_2_28_x86_64.whl \
    && python -m pip install -e .

COPY src/backend/ ./
COPY docker/backend-entrypoint.sh /usr/local/bin/backend-entrypoint
COPY docker/backend-worker-entrypoint.sh /usr/local/bin/backend-worker-entrypoint
RUN find scripts -type f -name '*.sh' -exec sed -i 's/\r$//' {} + \
    && sed -i 's/\r$//' /usr/local/bin/backend-entrypoint /usr/local/bin/backend-worker-entrypoint \
    && chmod +x /usr/local/bin/backend-entrypoint /usr/local/bin/backend-worker-entrypoint \
    && mkdir -p online_sessions online_tasks runtime logs

ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["/usr/local/bin/backend-entrypoint"]
