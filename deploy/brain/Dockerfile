# RobotsSecondBrain — container brain with optional CUDA (host nvidia-container-toolkit).
# Prefer a CUDA-capable host. Without GPU, matching falls back to a slow CPU path.
FROM python:3.12-slim-bookworm

ENV LANG=C.UTF-8 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    RSB_PORT=8443 \
    RSB_BIND_HOST=0.0.0.0 \
    RSB_MATCH_BACKEND=embedded

WORKDIR /opt/rsb

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY deploy/brain/requirements.txt /opt/rsb/requirements.txt
RUN pip3 install --no-cache-dir -r /opt/rsb/requirements.txt

COPY rsb_core /opt/rsb/rsb_core
COPY gpu_match_service /opt/rsb/gpu_match_service
COPY deploy/brain/run.py /opt/rsb/run.py

EXPOSE 8443
CMD ["python3", "/opt/rsb/run.py"]
