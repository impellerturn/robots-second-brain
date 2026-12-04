ARG BUILD_FROM=ghcr.io/home-assistant/amd64-base-python:3.12-alpine3.20
FROM ${BUILD_FROM}

ENV LANG=C.UTF-8 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    RSB_STORAGE=/data/rsb \
    RSB_PORT=8099

WORKDIR /opt/rsb

# Local Supervisor build context = this addon directory (self-contained).
COPY requirements.txt /opt/rsb/requirements.txt
RUN pip3 install --no-cache-dir -r /opt/rsb/requirements.txt

COPY rsb_core /opt/rsb/rsb_core
COPY run.py /opt/rsb/run.py
COPY rootfs /

RUN chmod +x /run.sh

CMD ["/run.sh"]
