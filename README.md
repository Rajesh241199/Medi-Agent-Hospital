<h1 align="center">MediAgent Hospital AI</h1>

<h3 align="center">
  An End-to-End Agentic AI Application for Hospital Operations
</h3>

<p align="center">
  <strong>From voice-enabled patient intake to a confirmed appointment, with human approvals and local AI inference.</strong>
</p>

<p align="center">
  <img alt="Python 3.11" src="https://img.shields.io/badge/Python-3.11-3776AB?logo=python&amp;logoColor=white">
  <img alt="FastAPI backend" src="https://img.shields.io/badge/FastAPI-Backend-009688?logo=fastapi&amp;logoColor=white">
  <img alt="LangGraph workflow orchestration" src="https://img.shields.io/badge/LangGraph-Orchestration-1C3C3C">
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-Database-4169E1?logo=postgresql&amp;logoColor=white">
  <img alt="React and TypeScript" src="https://img.shields.io/badge/React-TypeScript-3178C6?logo=react&amp;logoColor=white">
  <img alt="Ollama local inference" src="https://img.shields.io/badge/Ollama-Local%20Inference-111111?logo=ollama&amp;logoColor=white">
  <img alt="Faster Whisper speech to text" src="https://img.shields.io/badge/Faster%20Whisper-Speech--to--Text-6A4C93">
</p>

<p align="center">
  <a href="#overview">Overview</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#api">API</a> ·
  <a href="#testing">Testing</a> ·
  <a href="#roadmap">Roadmap</a>
</p>

## Overview

MediAgent connects the **Patient Kiosk**, **Clinical Assistant**, **Doctor**, and **Reception** workspaces in a single hospital workflow. A patient can speak or type an intake response, review what was captured, and submit it for staff review. The scheduling workflow then coordinates specialist acceptance, checks calendar availability, proposes a time, and waits for the required approvals before booking.

The agent’s role is to collect information, suggest a specialty, and propose eligible times. Staff retain control of routing and approvals. The application does not diagnose or determine clinical urgency.

### Current capabilities

| Capability | Implementation | Important qualification |
| --- | --- | --- |
| Voice and text intake | Faster Whisper transcribes audio locally into an editable kiosk response. | The patient reviews and sends the response. Recording never submits it automatically. |
| Visitor-guide Q&A | A local model answers from a bundled reference guide and cites the source section. | The guide cannot change intake records or book appointments. |
| Specialty routing | AI suggests a specialty for the clinical assistant to review. | The clinical assistant authorizes routing; the suggestion is advisory. |
| Appointment scheduling | LangGraph coordinates doctor acceptance, calendar checks, time approval, and patient confirmation. | Accepting a consultation does not approve a time or create a booking. |
| Doctor calendar and rescheduling | The Doctor workspace shows appointments in IST and accepts timing-change requests. | The current appointment remains booked until the replacement is approved and confirmed. |
| Reception workspace | Reception can verify confirmed appointments and view the department waiting queue. | The waiting queue shows due appointments, not all future bookings. |

## Architecture

```mermaid
flowchart LR
    K["Patient Kiosk"] --> C["Clinical review and routing"]
    C --> D["Doctor accepts consultation"]
    D --> S["Scheduling agent checks calendar and proposes a slot"]
    S --> A["Doctor approves exact time"]
    A --> P["Clinical Assistant records patient confirmation"]
    P --> B["Booking saved in PostgreSQL"]
    B --> R["Doctor calendar and Reception"]
    K -.-> V["Local voice transcription"]
    K -.-> G["Visitor guide with citations"]
```

- **React + TypeScript** provide the role-specific workspaces.
- **FastAPI** serves the application API and enforces role permissions.
- **LangGraph** runs the scheduling workflow in response to staff actions. **PostgreSQL** stores cases, proposals, appointments, and audit records.
- **Ollama** serves language-model requests locally. **Faster Whisper** handles local speech transcription.

## Quick Start

### 1. Prepare the local environment

Install Conda with Python 3.11, Node.js and npm compatible with the project’s Vite version, PostgreSQL, and Ollama. From the repository root, copy `.env.example` to `.env` if it doesn’t already exist, then configure your local database, Ollama model, and required secrets. The sample configuration uses PostgreSQL on port `5433` and Ollama on `11434`.

Use a local synthetic database with provisioned kiosk and staff accounts, departments, doctors, and future appointment slots. Migrations create the schema; they don’t provision accounts or demo availability.

```powershell
# From the repository root; skip creation if the Conda environment exists
conda create -n mediagent-hospital python=3.11
conda activate mediagent-hospital
Set-Location .\backend
python -m pip install -r requirements.txt -r requirements-voice.txt
```

For a new, empty local database, create it in PostgreSQL, verify `.env` points to it, then run `python -m alembic upgrade head` from `backend`.

While online, download the speech model and pull the Ollama model configured in `.env`. The example below uses `llama3.2:3b`.

```powershell
ollama pull llama3.2:3b
$env:MEDIAGENT_WHISPER_DIR = "$HOME\mediagent-models\faster-whisper-base"
python -c "import os; from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-whisper-base', local_dir=os.environ['MEDIAGENT_WHISPER_DIR'])"
```

### 2. Start the backend and frontend

Use two PowerShell terminals at the repository root. Keep PostgreSQL and Ollama running.

**Backend**

```powershell
Set-Location .\backend
conda activate mediagent-hospital
$env:MEDIAGENT_WHISPER_DIR = "$HOME\mediagent-models\faster-whisper-base"
$env:HF_HUB_OFFLINE = "1"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

**Frontend**

```powershell
Set-Location .\frontend
npm ci
npm run dev -- --host 127.0.0.1 --port 5173
```

Open [MediAgent](http://127.0.0.1:5173). After dependencies and models are installed, you can disconnect the internet and keep the local services running.

## API

The API runs at `http://127.0.0.1:8001`. The routes below require the appropriate kiosk session or staff role.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/api/v1/intake/{session_code}/demo-voice` | Transcribe a kiosk recording into editable text. |
| POST | `/api/v1/intake/{session_code}/demo-knowledge` | Answer an operational question from the bundled guide. |
| POST | `/api/v1/scheduling/cases/{case_id}/consultations` | Request a specialist consultation. |
| GET | `/api/v1/calendar/me` | Retrieve the signed-in doctor’s calendar. |
| POST | `/api/v1/calendar/me/appointments/{appointment_id}/reschedule` | Request a change to an existing booking. |
| GET | `/api/v1/scheduling/reception/appointments` | List confirmed appointments for Reception. |

## Testing

**Backend** (from `backend`, with the Conda environment active):

```powershell
python -m pytest tests/unit/test_demo_assistant.py -q
```

**Frontend** (from `frontend`):

```powershell
npm test
npm run build
```

Use an isolated synthetic database for scheduling integration tests.

**Verified on Windows:** With internet disconnected, voice filled the editable intake box, the visitor guide returned a cited answer, and a fresh appointment went through approval and patient confirmation before appearing in Reception. A separate rescheduling check verified that the original slot was released after the replacement was confirmed. See the [tested revision](https://github.com/Rajesh241199/Medi-Agent-Hospital/commit/e231b02).

To reproduce the timing-change test, start with two unused future slots for the same specialist. In the Doctor assistant, specify the appointment ID, date, and time, for example: `Move appointment #42 to 2027-01-05 11:30 AM`. Replace those values with a real booking and an available slot in your synthetic environment.

## Roadmap

- Define Reception cancellation and rescheduling permissions.
- Expand regression coverage for returning patients, expired approvals, concurrent bookings, and restarts.
- Validate role access and audit workflows with hospital stakeholders before any real-patient deployment.

**Data handling:** The current configuration is for local operation with synthetic data. Do not commit patient records, credentials, logs, database exports, or model files. A real-patient deployment requires hospital workflow validation and a security and privacy review.
