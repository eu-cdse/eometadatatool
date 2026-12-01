ARG GDAL_VERSION=3.11.0

FROM ghcr.io/osgeo/gdal:ubuntu-full-${GDAL_VERSION} AS base

RUN . /etc/os-release \
    && curl -fsSL \
    "https://packages.apache.org/artifactory/arrow/ubuntu/apache-arrow-apt-source-latest-${VERSION_CODENAME}.deb" \
    -o /tmp/apache-arrow-apt-source.deb \
    && dpkg -i /tmp/apache-arrow-apt-source.deb \
    && rm /tmp/apache-arrow-apt-source.deb

FROM base AS builder

RUN apt-get update \
    && apt-get install -y \
    software-properties-common \
    && add-apt-repository ppa:deadsnakes/ppa \
    && apt-get update \
    && apt-get install -y \
    python3.14

RUN apt-get install -y \
    build-essential python3.14-dev \
    git \
    libhdf4-alt-dev \
    zlib1g-dev \
    libjpeg-dev \
    pkg-config \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv /uv /uvx /bin/
ENV UV_FROZEN=1
ENV UV_LINK_MODE=copy
ENV CFLAGS="-Wno-incompatible-pointer-types"
WORKDIR /app
COPY uv.lock pyproject.toml ./

RUN uv sync --no-dev --no-editable --no-install-project

COPY . .

RUN uv sync --no-dev --no-editable


FROM base

RUN apt-get update \
    && apt-get install -y \
    software-properties-common \
    && add-apt-repository ppa:deadsnakes/ppa \
    && apt-get update \
    && apt-get install -y \
    python3.14 \
    libhdf4-0-alt \
    libjpeg8 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH"
ENV AWS_VIRTUAL_HOSTING=false
ENV AWS_HTTPS=YES
ENV GDAL_HTTP_TCP_KEEPALIVE=YES

ENTRYPOINT ["metadata_extract"]
