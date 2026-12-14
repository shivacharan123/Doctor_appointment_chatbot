# Clinic Assistant

[![Unit tests](https://github.com/shivacharan123/Doctor_appointment_chatbot/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/shivacharan123/Doctor_appointment_chatbot/actions/workflows/tests.yml)

A React and FastAPI prototype for finding a doctor and booking an appointment. A guided questionnaire narrows the choices, then the patient can review open slots and request a time.

**[Try the booking walkthrough](https://shivacharan123.github.io/shiva_charan_gaddala.github.io/demos/clinic.html)** · Sample slots only. The demo runs in your browser and creates no appointments.

```mermaid
flowchart LR
    UI[React + Vite] -->|/api| API[FastAPI]
    API --> Q[Questionnaire rules]
    Q --> D[JSON policies and doctor CSV]
    API --> B[Booking tool]
    B --> S[Local appointment CSV]
```

## How a booking works

1. The client submits the answers so far. The [questionnaire engine](backend/engine.py) builds the next step from [the question bank](backend/questions.json). Each selected area adds a follow-up question.
2. The [API](backend/main.py) checks the step ID and option IDs. The rules can stop the flow early or rank doctors using [policy.json](backend/policy.json).
3. The slot endpoint filters out past and booked times. The booking endpoint validates the request and returns HTTP 409 if the booking tool reports a conflict.

The browser flow uses explicit rules, so tests can check the sequence without calling a model. The separate conversational agent in [appointment_bot.py](backend/appointment_bot.py) uses additional model integrations.

## Run locally

Use Python 3.11 and Node.js 20 or later. Start in the repository root.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
cd backend
python -m uvicorn main:app --reload
```

In PowerShell, activate with `.\.venv\Scripts\Activate.ps1`. Check [API health](http://127.0.0.1:8000/api/health) or browse the [API docs](http://127.0.0.1:8000/docs).

Start a second terminal in the repository root.

```sh
cd clinic-assistant
npm ci
npm run dev
```

Open [localhost:5173](http://localhost:5173). Vite proxies `/api` to the backend.

## Test the questionnaire

From the repository root, run `python -m unittest discover -s tests -v` with pandas installed. The tests cover branching, option availability, exclusive selections and duplicate questions.

## Limits and next step

Use fictional data only. This prototype has no authentication and stores bookings in a local CSV. It is unsuitable for medical decisions or real patient records. Keep the API local.

The CSV makes the prototype easy to inspect, but two simultaneous bookings can race. The next step is a transactional database with a unique constraint on doctor, date and time, plus a test that submits competing bookings.
