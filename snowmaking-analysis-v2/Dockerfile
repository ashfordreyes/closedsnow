# syntax=docker/dockerfile:1

ARG PYTHON_VERSION=3.13
FROM python:${PYTHON_VERSION}-slim

ARG BUILD_REVISION=unknown

LABEL org.opencontainers.image.title="snowmaking-event-processor" \
      org.opencontainers.image.description="Advisory-only snowmaking image event processor" \
      org.opencontainers.image.revision="${BUILD_REVISION}"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8080 \
    CUDA_VISIBLE_DEVICES=-1

WORKDIR /app

# The build context is allow-listed by .dockerignore. Model, camera, ROI, and
# provider configuration must be immutable runtime bundles, never baked into
# the image.
COPY pyproject.toml ./
COPY cloud_handler.py ./
COPY src ./src

RUN pip install --no-cache-dir ".[cloud]" \
    && addgroup --system --gid 10001 snowmaking \
    && adduser --system --uid 10001 --ingroup snowmaking --home /app --no-create-home snowmaking

USER 10001:10001

EXPOSE 8080

# Runtime composition remains gated on an immutable registry object and a
# reviewed ProcessingServices factory supplied through environment settings.
CMD ["functions-framework", "--source=cloud_handler.py", "--target=cloud_event_entrypoint", "--signature-type=cloudevent"]
