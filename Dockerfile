FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MODEL_CACHE_DIR=/opt/models
WORKDIR /srv

COPY requirements.txt ./
COPY sdk ./sdk
RUN pip install --no-cache-dir -r requirements.txt

# Download the embedding model while building, so the running service needs no internet access.
COPY app/__init__.py app/embedding_model.py ./app/
# It is saved readable by its owner only, so open it up for the non-root user the service runs as.
RUN python -m app.embedding_model && chmod -R a+rX /opt/models
ENV HF_HUB_OFFLINE=1

COPY . .
RUN useradd --system --create-home memory
USER memory

EXPOSE 8000
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

FROM runtime AS test
USER root
RUN pip install --no-cache-dir -r requirements-dev.txt
USER memory
CMD ["pytest", "-p", "no:cacheprovider"]

# Keep the service image as the default build target.
FROM runtime AS final
