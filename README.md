# Clinic Assistant

The project has one browser UI: a React app in `clinic-assistant`. The Python
backend in `backend/main.py` exposes the triage and appointment functionality as
a FastAPI JSON API.

## Run locally

Start the API in one PowerShell terminal:

```powershell
cd D:\NEW_downloads\for_vs_coding\medAI_chatbot\clinic-ai-chatbot\backend
..\mdvenv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn main:app --reload
```

The API is available at `http://127.0.0.1:8000`; interactive API documentation
is at `http://127.0.0.1:8000/docs`.

In a second terminal, start the React app:

```powershell
cd D:\NEW_downloads\for_vs_coding\medAI_chatbot\clinic-ai-chatbot\clinic-assistant
npm install
npm run dev
```

Open the URL Vite prints, normally `http://localhost:5173`. Vite proxies `/api`
requests to the local FastAPI server.

## API endpoints

- `POST /api/triage/step` — get the next question for the submitted answers.
- `POST /api/triage/answer` — validate an answer, detect emergency flags, and
  return the next question or doctor recommendations.
- `GET /api/doctors` — list bookable doctors.
- `GET /api/doctors/{doctor_name}/slots` — list available future slots.
- `POST /api/appointments` — book an available slot.

Doctor and triage data come from `backend/doctors.csv`, `questions.json`, and
`policy.json`. Bookings are written to `backend/appointments.csv`.

This local-development setup does not authenticate API requests. Do not expose it
to the public internet as-is; production deployment needs user authentication,
HTTPS, and appropriate data protection.