# The official image already carries the PostgreSQL apt repository, which has PostGIS for amd64 and arm64.
FROM postgres:18.7-trixie
RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-18-postgis-3 \
 && rm -rf /var/lib/apt/lists/*
