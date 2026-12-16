FROM lightmem-ego-backend-amd64:812e83c

# HippoRAG uses pandas and PyArrow for its Parquet embedding store.
ARG PIP_INDEX_URL=https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple
RUN python -m pip install --only-binary=:all: pandas==2.3.3 pyarrow==22.0.0

COPY src/backend/ /app/backend/
