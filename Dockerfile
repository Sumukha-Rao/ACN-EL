FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS python-deps

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

FROM python-deps AS app

COPY algorithms/ algorithms/
COPY backend/ backend/
COPY configs/ configs/
COPY experiments/ experiments/
COPY frontend/ frontend/
COPY monitoring/ monitoring/
COPY simulation/ simulation/

FROM app AS dashboard

RUN groupadd --gid 10001 acn \
    && useradd --uid 10001 --gid acn --no-create-home acn \
    && install -d -o acn -g acn /app/var/runs \
    && chmod 2775 /app/var /app/var/runs \
    && chown acn:acn /app/var
USER acn
EXPOSE 5000
# SQLite uses the database's file mode for the WAL and shared-memory files.
CMD ["sh", "-c", "umask 0002 && touch var/monitor.sqlite3 && chmod g+w var/monitor.sqlite3 && exec python -m backend.app --host 0.0.0.0"]

FROM python-deps AS worker

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        build-essential git pkg-config libconfig-dev libevent-dev libnl-3-dev libnl-genl-3-dev \
        ethtool hostapd iproute2 iputils-ping iperf3 iw kmod net-tools \
        openvswitch-switch procps psmisc rfkill wpasupplicant \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir 'setuptools==75.8.2' wheel 'numpy==1.26.4' 'contourpy<1.4' \
    'FlightRadarAPI==1.6.3' 'bitstring==5.0.0' 'skyfield==1.55' 'six==1.17.0' psutil requests

# The worker runs headless. Mininet-WiFi selects a GUI backend at import time.
RUN set -eux; \
    cd /tmp; \
    for source in \
        'mininet/mininet 6eb8973c0bfd13c25c244a3871130c5e36b5fbd7' \
        'intrig-unicamp/mininet-wifi 90c2d1df56fe11aa49ef07cf86fd166e842e8761' \
        'ramonfontes/wmediumd 63e9fc995cfb260065c7a0d4c2b14f715f224436' \
        'ramonfontes/mac80211_hwsim_mgmt 9d2cb2138bc41d1ee0227b4770aa8fc76f52fa13'; do \
        set -- $source; \
        dir="${1##*/}"; \
        git init "$dir"; \
        git -C "$dir" fetch --depth 1 "https://github.com/$1.git" "$2"; \
        git -C "$dir" checkout --detach FETCH_HEAD; \
    done; \
    make -C mininet PYTHON=python install-mnexec; \
    pip install --no-cache-dir --no-build-isolation ./mininet; \
    sed -i "s/^matplotlib.use('TkAgg')$/matplotlib.use('Agg')/" mininet-wifi/mn_wifi/telemetry.py; \
    pip install --no-cache-dir --no-build-isolation ./mininet-wifi; \
    make -C wmediumd install; \
    make -C mac80211_hwsim_mgmt install; \
    pip check; \
    python -c 'from mn_wifi.net import Mininet_wifi'; \
    rm -rf mininet mininet-wifi wmediumd mac80211_hwsim_mgmt

COPY --from=app /app /app
COPY --chmod=755 scripts/start-docker-worker.sh /usr/local/bin/start-docker-worker
ENTRYPOINT ["start-docker-worker"]
CMD ["python", "-m", "simulation.worker"]

FROM dashboard AS default
