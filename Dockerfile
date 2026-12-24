# AGX with the usual CTF tools inside, for macOS and for anyone who would rather not install them.
#
#   podman build -t agx .
#   podman run --rm --security-opt seccomp=unconfined --security-opt unmask=ALL agx demo
#
# The two options let the solver start its own sandbox (bubblewrap) inside the container; docs/DOCKER.md explains them
# and has the ones for Docker.
FROM docker.io/library/debian:trixie-slim

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl git python3 python3-venv python3-pip bubblewrap sqlite3 \
        file binutils gdb ltrace strace xxd bsdextrautils netcat-openbsd openssl socat patchelf \
        binwalk foremost steghide libimage-exiftool-perl pngcheck tshark tcpdump sqlmap ffuf \
        john hashcat hydra fcrackzip unzip p7zip-full xz-utils zstd qpdf poppler-utils imagemagick sox \
        gcc g++ make nodejs php-cli ruby default-jre-headless \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 1000 agx
COPY --chown=agx:agx . /opt/agx
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir -q -r /opt/agx/requirements.txt 'pillow>=13.0' \
    && ln -s /opt/venv/bin/python /usr/local/bin/agx-python \
    && printf '#!/bin/sh\nexec /opt/venv/bin/python /opt/agx/src/agx.py "$@"\n' > /usr/local/bin/agx && chmod +x /usr/local/bin/agx

USER agx
WORKDIR /home/agx
ENV AGX_STATE_DIR=/home/agx/data/state AGX_CONFIG_FILE=/home/agx/data/config.env HOME=/home/agx LANG=C.UTF-8
RUN mkdir -p data/state && agx ctf setup
VOLUME ["/home/agx/data", "/home/agx/ctf_runs"]
ENTRYPOINT ["agx"]
