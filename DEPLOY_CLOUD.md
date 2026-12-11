# Free 24/7 Cloud Deployment Guide — SAARTHI Child Safety AI

SAARTHI serves both the **React frontend** and the **FastAPI + PyTorch backend** on a single port, with a lightweight Docker setup (`Dockerfile`, `backend/requirements-cloud.txt`, `render.yaml`).

---

## Deploy Free on Render (No Credit Card Required)

1. **Push your project to a GitHub repository**
   - Make sure `backend/.env`, `backend/*.db`, `venv/`, `.node/`, and `frontend/node_modules/` are NOT pushed (already listed in `.gitignore`).
   - Make sure `Dockerfile`, `render.yaml`, `backend/requirements-cloud.txt`, `AIengine/violence_model.py`, `AIengine/violence_model_improved_best.pth`, `AIengine/resnet18-f37072fd.pth`, `backend/`, and `frontend/` are pushed.

2. **Create a Free Render Web Service**
   - Sign in at https://render.com with your GitHub account.
   - Click **New + → Web Service** and connect your GitHub repository.
   - Render detects `Dockerfile` / `render.yaml` automatically:
     - **Runtime**: `Docker`
     - **Instance Type**: `Free` ($0/month)

3. **Set Environment Variables in Render**
   Under **Environment** (before or after clicking Deploy), set:
   - `SMTP_HOST` = `smtp.gmail.com`
   - `SMTP_PORT` = `587`
   - `SMTP_USER` = your Gmail sender address (e.g., `jyothikachowdhary07@gmail.com`)
   - `SMTP_PASSWORD` = your 16-character Google App Password
   - `SAARTHI_ADMIN_NAME` = `Jyothika`
   - `SAARTHI_ADMIN_EMAIL` = `jyothikachowdhary07@gmail.com`
   - `SAARTHI_ADMIN_PASSWORD` = your chosen Admin password

4. **Deploy & Copy Your One-Click Link**
   - Click **Deploy Web Service** (first Docker build takes ~4–6 minutes).
   - Once **Live**, Render gives you a permanent public URL like:
     `https://saarthi-child-safety-ai.onrender.com`
   - *(Note on Free Tier: Render spins down after 15 minutes of inactivity, so the first open after sleeping takes ~30–60 seconds to wake up.)*

---

## Alternative: Oracle Cloud Always Free (24 GB RAM, Never Sleeps)
- If you want 24/7 hosting without Render's 15-minute sleep or 512 MB RAM cap, create an **Oracle Cloud Always Free** ARM VM (up to 24 GB RAM), install Docker, and run:
  ```bash
  docker build -t saarthi .
  docker run -d -p 80:7860 --env-file backend/.env saarthi
  ```
