FROM python:3.13-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    gdal-bin \
    libgdal-dev \
    libgeos-dev \
    libproj-dev \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

RUN groupadd --gid 1000 app && useradd --uid 1000 --gid app --create-home app

COPY pyproject.toml manage.py /app/
COPY config /app/config/
COPY stations /app/stations/
COPY routing /app/routing/
COPY tests /app/tests/
COPY scripts /app/scripts/
COPY benchmarks /app/benchmarks/

RUN pip install --upgrade pip && pip install ".[dev]" \
    && GDAL_PATH=$(gdal-config --prefix) && export GDAL_LIBRARY_PATH="${GDAL_PATH}/lib/libgdal.so" \
    && export GEOS_LIBRARY_PATH="${GDAL_PATH}/lib/libgeos_c.so"

COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh && chown -R app:app /app

USER app
EXPOSE 8000
ENTRYPOINT ["/entrypoint.sh"]
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "2"]