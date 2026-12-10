FROM python:3.14-slim
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir --require-hashes -r requirements.txt
COPY manage.py ./
COPY core/ ./core/
COPY fuel_stations/ ./fuel_stations/
COPY trip_planning/ ./trip_planning/
COPY data/station-coordinates.csv data/us-boundary.geojson.gz ./data/
RUN groupadd --system app && useradd --system --gid app app && mkdir -p /app/logs && chown app:app /app/logs
USER app
EXPOSE 8000
