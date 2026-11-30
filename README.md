# Synerbyte EmailAgent — AI Email Triage & RAG Drafting

A containerized AI agent for B2B inboxes. It classifies incoming email, applies a Gmail label, suggests a routing queue and prepares reply drafts for human review. It runs in **Shadow Mode**: it never sends a reply to a customer.

The current triage prompt is written for a transport and logistics business (in French). Adapt it in `agent_ia.py` for other activities.

## How it works

1. **Gmail worker** (`worker_gmail.py`): connects over IMAP, checks every 15 seconds, and processes up to 5 of today's unread messages per cycle. Messages are read without being marked as read.
2. **Triage** (`agent_ia.py`): an LLM returns a structured decision validated with **Pydantic**: category, suggested queue, urgency, confidence score and justification.

   | Category | Suggested queue |
   |---|---|
   | `COTATION` (quote request) | `devis@` |
   | `LITIGE` (dispute) | `litiges@` |
   | `FACTURE` (invoice) | `compta@` |
   | `SPAM` | `ARCHIVE` |
   | `A_VERIFIER` (human review) | `humain@` |

   Queues are suggestions recorded in the log: no email is forwarded or archived.
3. **Guardrails**: a confidence score below **0.85** sends the message to human review. So does an unreadable or image-only PDF (only page 1 is read, no OCR), or content longer than 3,000 characters. The worker keeps at most the first 2,800 characters of the email body.
4. **RAG drafting** (`rag_engine.py`): for quotes and disputes, relevant passages from your own `.md`, `.txt` or `.csv` files in `./data` are retrieved by keyword overlap (no vector database). The model is instructed to use only those passages and to write a placeholder instead of inventing a price. The result is saved as a **Gmail draft**. Always review it before sending.
5. **Supervision**: decisions are logged to `logs_tri.csv` and shown on a dashboard that refreshes every 10 seconds.

Optionally, the worker emails an internal reviewer (`EMAIL_VALIDATEUR_HUMAIN`) when a draft is ready. This notification is the only email it sends.

## Tech stack

- **Backend:** Python 3.12 (Docker image), FastAPI, Uvicorn, Pydantic, pypdf
- **AI:** Groq API through the OpenAI Python SDK. Defaults: `llama-3.3-70b-versatile` for triage, `openai/gpt-oss-20b` for drafting
- **Email:** Gmail over IMAP and SMTP, with a Google app password
- **Deployment:** Docker Compose (API and worker services)

## Quick start

1. Copy `.env.example` to `.env` and fill it in. The Gmail account needs 2-Step Verification to create an [app password](https://myaccount.google.com/apppasswords).
2. Create the local files that Docker Compose mounts. They must exist first, otherwise Docker creates folders with these names.

   ```bash
   # macOS / Linux
   mkdir -p data && touch logs_tri.csv deja_traites.txt
   ```

   ```powershell
   # Windows PowerShell
   New-Item -ItemType Directory -Force data
   foreach ($f in "logs_tri.csv", "deja_traites.txt") { if (-not (Test-Path $f)) { New-Item -ItemType File $f } }
   ```

3. Add your knowledge-base files (rates, dispute procedure…) to `data/`. Without them, no draft can be generated, and quote or dispute messages are retried on later cycles.
4. Start the services. The worker begins processing the mailbox immediately, so try it on a test account first.

   ```bash
   docker compose up --build
   ```

## Endpoints

| URL | Purpose |
|---|---|
| `http://localhost:8000/docs` | Interactive API documentation |
| `POST /trier-mail` | Classify one email (optional base64 PDF). Not logged to the dashboard |
| `GET /dashboard` | Supervision dashboard, fed by the Gmail worker |
| `GET /health` | Health check |

## Limitations

- The API and dashboard have **no authentication**, and the dashboard shows senders and subjects. Keep port 8000 private; do not expose it to the internet as is.
- Email content is sent to the Groq API. Check your data-protection obligations before using real customer mail.
- Email text is untrusted input to the model, so keep a human in the loop before sending any draft.
- `LLM_BASE_URL` applies to triage only; drafting always calls Groq.

## Agent skill

`agensi-skill/` contains a standalone version of the triage workflow for AI agents with their own email tools, with stricter safety rules.

---
**Author:** Youssef Achou — Forward Deployed Engineer & Founder at [Synerbyte](https://synerbyte.eu)
