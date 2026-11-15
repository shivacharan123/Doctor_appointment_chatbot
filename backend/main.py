"""FastAPI endpoints for the clinic triage and appointment frontend."""

import os
import re
from datetime import datetime
import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import appointment_bot as appt
import engine

app = FastAPI(title="Clinic Assistant API", version="1.0.0")

cors_origins = [
    origin.strip().rstrip("/")
    for origin in os.getenv("CORS_ORIGINS", "").split(",")
    if origin.strip()
]
if not cors_origins:
    cors_origins = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "https://doctor-appointment-chatbot-f3xh.vercel.app/",
    ]

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


class TriageStepRequest(BaseModel):
    answers: dict[str, list[str]] = Field(default_factory=dict)


class TriageAnswerRequest(TriageStepRequest):
    step_id: str
    picked: list[str]


class AppointmentRequest(BaseModel):
    doctor_name: str
    date: str
    time: str
    patient_name: str
    mobile: str


def _triage_step(answers: dict[str, list[str]]) -> dict | None:
    step_id = engine.next_step_id(answers)
    if step_id is None:
        return None

    bank = engine.load_bank()
    step = engine.get_step(bank, step_id, answers)
    sequence = engine.sequence(answers)
    return {
        "id": step["id"],
        "question": step["question"],
        "multi": step["multi"],
        "options": [
            {"id": option["id"], "label": option["label"]}
            for option in step["options"]
        ],
        "index": sequence.index(step_id) + 1,
        "total": len(sequence),
    }


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/api/triage/step")
def triage_step(request: TriageStepRequest) -> dict:
    step = _triage_step(request.answers)
    if step is None:
        raise HTTPException(status_code=400, detail="Triage is already complete.")
    return {"step": step}


@app.post("/api/triage/answer")
def triage_answer(request: TriageAnswerRequest) -> dict:
    expected_step_id = engine.next_step_id(request.answers)
    if expected_step_id is None:
        raise HTTPException(status_code=400, detail="Triage is already complete.")
    if request.step_id != expected_step_id:
        raise HTTPException(status_code=400, detail="This is not the current triage question.")

    bank = engine.load_bank()
    step = engine.get_step(bank, expected_step_id, request.answers)
    option_ids = {option["id"] for option in step["options"]}
    if any(option_id not in option_ids for option_id in request.picked):
        raise HTTPException(status_code=422, detail="One or more selected options are invalid.")
    if not step["multi"] and len(request.picked) > 1:
        raise HTTPException(status_code=422, detail="Please select only one option.")

    error = engine.validate(step, request.picked)
    if error:
        raise HTTPException(status_code=422, detail=error)

    answers = {**request.answers, expected_step_id: request.picked}
    flags = engine.red_flags(step, request.picked)
    if flags:
        return {
            "status": "emergency",
            "flags": flags,
            "message": engine.EMERGENCY_MSG,
        }

    next_step = _triage_step(answers)
    if next_step is not None:
        return {"status": "question", "answers": answers, "step": next_step}

    result = engine.recommend(
        bank,
        engine.load_policy(),
        engine.load_doctors(),
        answers,
    )
    return {"status": "result", "answers": answers, "result": result}


@app.get("/api/doctors")
def list_doctors() -> list[dict]:
    return appt.bookable_doctors()


@app.get("/api/doctors/{doctor_name}/slots")
def doctor_slots(doctor_name: str) -> dict:
    appointments = appt.load_appointments()
    available = appointments[
        (appointments["doctor"] == doctor_name) & (~appointments["is_booked"])
    ]
    now = datetime.now()
    slots: dict[str, list[str]] = {}
    for row in available.to_dict("records"):
        slot = datetime.strptime(f"{row['date']} {row['time']}", "%Y-%m-%d %H:%M")
        if slot > now:
            slots.setdefault(row["date"], []).append(row["time"])
    return {"slots": dict(sorted(slots.items()))}


@app.post("/api/appointments")
def create_appointment(request: AppointmentRequest) -> dict:
    patient_name = request.patient_name.strip()
    mobile = request.mobile.strip()
    if not re.fullmatch(r"[A-Za-z][A-Za-z .'-]*", patient_name):
        raise HTTPException(status_code=422, detail="Enter a valid full name.")
    if not re.fullmatch(r"\d{10}", mobile):
        raise HTTPException(status_code=422, detail="Mobile number must be exactly 10 digits.")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", request.date):
        raise HTTPException(status_code=422, detail="Date must use YYYY-MM-DD format.")
    if not re.fullmatch(r"\d{2}:\d{2}", request.time):
        raise HTTPException(status_code=422, detail="Time must use HH:MM format.")

    result = appt.book_appointment.invoke({
        "doctor_name": request.doctor_name,
        "date": request.date,
        "time": request.time,
        "patient_name": patient_name,
        "mobile": mobile,
    })
    if not str(result).startswith("✅"):
        raise HTTPException(status_code=409, detail=str(result))

    return {
        "message": "Appointment successfully booked.",
        "appointment": {
            "doctor_name": request.doctor_name,
            "date": request.date,
            "time": request.time,
            "patient_name": patient_name,
        },
    }
