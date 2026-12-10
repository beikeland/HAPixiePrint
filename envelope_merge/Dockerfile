# ---- stage 1: build libpostal and the python binding --------------------------------------
FROM python:3.12-slim-bookworm AS libpostal
RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential autoconf automake libtool pkg-config git curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN git clone --depth 1 --branch v1.1.4 https://github.com/openvenues/libpostal /src \
    && cd /src && ./bootstrap.sh \
    && ./configure --datadir=/data --disable-data-download \
         $( [ "$(uname -m)" = x86_64 ] || echo --disable-sse2 ) \
    && make -j"$(nproc)" && make install && ldconfig
# postal 1.1.11 needs libpostal >= 1.1.3 (the old v1.1 tag lacks the near-dupe API)
RUN pip wheel --no-cache-dir -w /wheels postal==1.1.11

# ---- stage 2: runtime -------------------------------------------------------------------------
FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends \
      libcairo2 fontconfig curl ca-certificates cups-ipp-utils \
    && rm -rf /var/lib/apt/lists/*
COPY --from=libpostal /usr/local/lib/libpostal* /usr/local/lib/
COPY --from=libpostal /usr/local/bin/libpostal_data /usr/local/bin/
COPY --from=libpostal /wheels /wheels
RUN ldconfig
COPY requirements.txt /requirements.txt
RUN pip install --no-cache-dir /wheels/*.whl -r /requirements.txt
COPY app /app
COPY run.sh /run.sh
WORKDIR /app
CMD ["/run.sh"]
