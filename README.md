# Synerbyte EmailAgent — AI Email Triage & RAG Pipeline

Automated, containerized AI agent connecting to the **Gmail API** to classify, prioritize, and auto-label incoming B2B emails in real time using **FastAPI**, **Groq (Llama-3.1-8B)**, and a **RAG** context engine.

## Tech Stack
- **Backend & API:** Python 3.14, FastAPI, Uvicorn, Pydantic
- **AI & Orchestration:** Groq API (llama-3.1-8b-instant), RAG Pipeline
- **Integrations:** Google Gmail API (OAuth 2.0)
- **Deployment:** Docker, Docker Compose

## Quick Start
1. Copy `.env.example` to `.env` and add your `GROQ_API_KEY` + Google OAuth `credentials.json`.
2. Run `docker compose up --build`.
3. Open `http://localhost:8000/docs` to trigger triage runs or inspect health metrics.

---
**Author:** Youssef Achou — Forward Deployed Engineer & Founder at [Synerbyte](https://synerbyte.eu)
