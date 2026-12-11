# ==============================================================================
# SAARTHI Child Safety AI — Memory-Optimized Cloud Dockerfile (Render / Free Tier)
# ==============================================================================

# Stage 1: Build React Frontend
FROM node:20-slim AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: Python AI Backend + Static Frontend
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TORCH_HOME=/app/.cache/torch \
    OMP_NUM_THREADS=1 \
    MKL_NUM_THREADS=1 \
    PORT=7860

WORKDIR /app

# Install CPU PyTorch first (keeps image compact and avoids multi-GB CUDA downloads)
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu \
    torch torchvision

COPY backend/requirements-cloud.txt ./backend/requirements-cloud.txt
RUN pip install --no-cache-dir -r backend/requirements-cloud.txt

# Copy only required AI engine files & weights for video violence detection
RUN mkdir -p /app/AIengine
COPY AIengine/violence_model.py ./AIengine/violence_model.py
COPY AIengine/violence_model_improved_best.pth ./AIengine/violence_model_improved_best.pth
COPY AIengine/resnet18-f37072fd.pth ./AIengine/resnet18-f37072fd.pth

# Pre-populate Torch Hub cache with bundled ResNet18 weights
RUN mkdir -p /app/.cache/torch/hub/checkpoints && \
    cp /app/AIengine/resnet18-f37072fd.pth /app/.cache/torch/hub/checkpoints/resnet18-f37072fd.pth

# Copy backend code and models
COPY backend/ ./backend/

# Copy built frontend static assets
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

RUN mkdir -p /app/backend/snapshots /app/backend/known_faces && \
    chmod -R 777 /app/backend

EXPOSE 7860

CMD ["sh", "-c", "uvicorn main:app --app-dir backend --host 0.0.0.0 --port ${PORT:-7860} --workers 1"]
