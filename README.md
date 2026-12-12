<h1 align="center">MediAgent Hospital AI</h1>

<h3 align="center">End-to-End Agentic AI for Hospital Operations</h3>

<p align="center">
  <strong>Connect patient intake, clinical review, specialist scheduling, and reception in one workflow.</strong>
</p>

<p align="center">
  <img alt="Python 3.11" src="https://img.shields.io/badge/Python-3.11-3776AB?logo=python&amp;logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-Backend-009688?logo=fastapi&amp;logoColor=white">
  <img alt="LangGraph" src="https://img.shields.io/badge/LangGraph-Orchestration-1C3C3C">
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-Database-4169E1?logo=postgresql&amp;logoColor=white">
  <img alt="React and TypeScript" src="https://img.shields.io/badge/React-TypeScript-3178C6?logo=react&amp;logoColor=white">
  <img alt="Ollama" src="https://img.shields.io/badge/Ollama-Local%20Inference-111111">
  <img alt="Faster Whisper" src="https://img.shields.io/badge/Faster%20Whisper-Voice%20Intake-6A4C93">
</p>

<p align="center">
  <a href="#overview">Overview</a> ·
  <a href="#benefits-for-hospital-teams">Benefits</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#api">API</a> ·
  <a href="#testing">Testing</a>
</p>

## Overview

MediAgent takes an intake from the patient kiosk through clinical review, specialist acceptance, appointment-time approval, and patient confirmation. The confirmed booking appears in both the Doctor calendar and Reception workspace.

The agent collects intake information, suggests a specialty for staff review, and checks calendar availability to propose a time. Staff retain control of clinical routing and approvals. A consultation can be accepted without approving a time, and an approved time is not booked until staff record the patient's confirmation.


## How the agentic workflow works

MediAgent does more than answer questions. It uses **LangGraph to coordinate a multi-step workflow** that reads current case and calendar data, proposes an action, waits for human decisions, and updates the booking only when the required conditions are met.

| Stage | What the AI or workflow does | What controls the outcome |
| --- | --- | --- |
| **Understand the intake** | Converts speech to editable text and collects information for staff review. | The patient checks the transcript and submits it. |
| **Suggest a specialty** | Uses a local model to recommend a department for the reported concern. | A clinical assistant reviews the intake and authorizes the referral. The recommendation is not a diagnosis. |
| **Find an eligible slot** | After the doctor accepts the consultation, the scheduling workflow checks PostgreSQL for eligible times and proposes a specific slot. | Calendar rules exclude blocked, past, or conflicting slots. If no eligible slot exists, the case is flagged for staff intervention. |
| **Wait for approval** | Tracks the case through separate consultation, time-approval, and patient-confirmation stages. Each authorized action resumes the workflow from the stored case state. | The doctor approves the exact time. The clinical assistant records the patient's confirmation. Neither step can substitute for the other. |
| **Book or reschedule** | Rechecks availability before saving the booking. A timing-change request creates a replacement proposal without immediately moving the current appointment. | The original booking remains active until the replacement is confirmed. Doctor and Reception views then reflect the updated booking. |

### Example: A doctor requests a timing change

> Move appointment #42 to 2027-01-05 11:30 AM

The scheduling assistant resolves the appointment and requested time, checks the doctor's calendar, and previews the change. Submitting the request creates a new proposal. It does **not** move the existing booking. The workflow applies the change only after doctor approval, recorded patient confirmation, and a final availability check.

**Design principle: AI proposes, people approve, and the backend enforces the rules.** Local language models support intake and specialty suggestions. Scheduling rules and role checks control what can actually be booked.


## Benefits for hospital teams

| Benefit | What it means in practice |
| --- | --- |
| **Less re-entry at intake** | Patients can dictate or type their responses, review them, and pass the same intake to clinical staff. |
| **Fewer calls to find a time** | The scheduling agent checks available slots before proposing one, so staff can review a specific time instead of starting from a blank calendar. |
| **Clearer handoffs** | Clinical assistants, doctors, and reception staff can see where a case stands and distinguish a pending request from a confirmed booking. |
| **Safer timing changes** | The original appointment stays booked while the replacement is reviewed. It is released only after the new time is confirmed. |
| **Answers to routine visitor questions** | Visitors can look up operational information, such as where to check in, and see which guide section supports the answer. |
| **Less dependence on internet connectivity** | Speech recognition, language-model inference, and scheduling run locally once dependencies and models are installed. |

## Workspaces

| Workspace | Capabilities |
| --- | --- |
| **Patient Kiosk** | Register a visit, type or dictate intake responses, edit the transcript before sending, and ask the source-cited visitor guide. |
| **Clinical Assistant** | Review the intake, authorize a specialty referral, send a consultation request, and record patient confirmation. |
| **Doctor** | Accept consultations, approve proposed times, view the calendar in IST, and request a timing change. |
| **Reception** | Verify confirmed appointments and view due appointments in the department waiting queue. |

## Architecture

```mermaid
flowchart LR
    K["Patient Kiosk"] --> C["Clinical review and routing"]
    C --> D["Doctor accepts consultation"]
    D --> S["Scheduling agent proposes an eligible slot"]
    S --> A["Doctor approves exact time"]
    A --> P["Clinical Assistant records patient confirmation"]
    P --> B["Booking saved in PostgreSQL"]
    B --> R["Doctor calendar and Reception"]
    K -.-> V["Local voice transcription"]
    K -.-> G["Source-cited visitor guide"]
```

**React and TypeScript** provide the four workspaces. **FastAPI** enforces role permissions and exposes workflow actions. **LangGraph** coordinates scheduling decisions, and **PostgreSQL** stores cases, proposals, appointments, and audit records. **Ollama** and **Faster Whisper** handle local inference and speech transcription.

## Quick Start

### Prerequisites

Use Windows with Conda and Python 3.11, Node.js and npm, PostgreSQL, and Ollama. Copy `.env.example` to `.env` if it does not exist, then configure the database connection, Ollama model, and required secrets. The sample configuration uses PostgreSQL on port `5433` and Ollama on port `11434`.

The local database needs provisioned kiosk and staff accounts, departments, specialists, and future appointment slots. Never commit `.env`.

### Install and download models

From the repository root:

```powershell
# Skip the create command if this environment already exists
conda create -n mediagent-hospital python=3.11
conda activate mediagent-hospital
Set-Location .\backend
python -m pip install -r requirements.txt -r requirements-voice.txt
```

For a new local database, create it in PostgreSQL, check the connection in `.env`, and run `python -m alembic upgrade head` from `backend`. Migrations create the schema; account and calendar provisioning are separate.

While online, download the speech model and pull the Ollama model named in `.env`. The example uses `llama3.2:3b`.

```powershell
ollama pull llama3.2:3b
$env:MEDIAGENT_WHISPER_DIR = "$HOME\mediagent-models\faster-whisper-base"
python -c "import os; from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-whisper-base', local_dir=os.environ['MEDIAGENT_WHISPER_DIR'])"
```

### Start the application

Open two PowerShell terminals at the repository root. Keep PostgreSQL and Ollama running.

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

Open [MediAgent](http://127.0.0.1:5173).

## API

The API runs at `http://127.0.0.1:8001`. These routes require the appropriate kiosk session or staff role.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/api/v1/intake/{session_code}/demo-voice` | Transcribe a kiosk recording. |
| POST | `/api/v1/intake/{session_code}/demo-knowledge` | Answer an operational question from the visitor guide. |
| POST | `/api/v1/scheduling/cases/{case_id}/consultations` | Request a specialist consultation. |
| GET | `/api/v1/calendar/me` | Retrieve the signed-in doctor's calendar. |
| POST | `/api/v1/calendar/me/appointments/{appointment_id}/reschedule` | Request a timing change for an existing appointment. |
| GET | `/api/v1/scheduling/reception/appointments` | List confirmed bookings for Reception. |

## Testing

From `backend`, with the Conda environment active:

```powershell
python -m pytest tests/unit/test_demo_assistant.py -q
```

From `frontend`:

```powershell
npm test
npm run build
```

Use a separate database for integration tests. The [validated revision](https://github.com/Rajesh241199/Medi-Agent-Hospital/commit/e231b02) was rehearsed on Windows: voice intake, cited visitor-guide answers, and a fresh booking through Reception worked without internet. A separate rescheduling check verified that the original slot was released after the replacement was confirmed.

## Deployment considerations

The current validation covers local operation. Before clinical deployment, validate workflows with hospital staff and review access controls, privacy, audit logging, and operational support. MediAgent supports hospital operations; it does not make diagnoses or replace clinical judgment.
