FROM docker.io/library/python:3.11-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
    mesa-va-drivers intel-media-va-driver i965-va-driver \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY cameras.py clips.py nvr_ops.py /app/
COPY web/ /app/web/
ENV PYTHONUNBUFFERED=1 TZ=UTC
CMD ["python", "/app/cameras.py"]
