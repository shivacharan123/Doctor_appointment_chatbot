"""
Appointment-booking agent: RAG over the clinic's doctors + CSV slot table.

Single source of truth: doctors.csv (via engine.py). The doctors this bot lists,
and the slots it creates, come from the same list the suggestion bot uses, and
only doctors that pass policy.json (qualification rules) are bookable.

Changes vs. the original script:
  * No side effects at import time (embeddings / LLM are created lazily).
  * `run_appointment_turn()` replaces the console chat loop.
  * The system prompt accepts a {context} block so the agent knows when the
    suggestion chatbot has already picked a doctor.
  * Slots are generated from doctors.csv and topped up automatically so there are
    always free slots for the next 7 days (new doctors / new days are added).
  * Tools: literal (non-regex) doctor matching, no past slots, CSV read as strings.
"""
import logging
import os
import re
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from langchain.tools import tool
from langchain_classic.agents import AgentExecutor, create_tool_calling_agent
from langchain_community.vectorstores import FAISS
from langchain_core.documents import Document
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_groq import ChatGroq

import engine

BASE = Path(__file__).parent
load_dotenv(BASE / ".env")  # needs GROQ_API_KEY and GOOGLE_API_KEY in .env
log = logging.getLogger(__name__)

APPOINTMENT_FILE = BASE / "appointments.csv"
TIMES = ["09:00", "10:00", "11:00", "12:00", "14:00", "15:00", "16:00", "17:00"]
DAYS_AHEAD = 7
COLUMNS = ["doctor", "date", "time", "is_booked", "patient_name", "mobile"]


# ============================================================
# 1. Doctors (doctors.csv) + RAG
# ============================================================
def bookable_doctors() -> list:
    """Doctors from doctors.csv that satisfy policy.json (same rule as the suggestion bot)."""
    policy = engine.load_policy()
    return [
        d for d in engine.load_doctors().to_dict("records")
        if any(engine.ineligible_reason(d, policy, age) is None for age in ("child", "adult"))
    ]


@lru_cache(maxsize=1)
def get_retriever():
    """Restart the app after editing doctors.csv (this index is built once)."""
    docs = [
        Document(page_content=(
            f"Name: {d['name']}\nSpecialty: {d['specialization']}\n"
            f"Qualification: {d['education']}\nAvailability: {d.get('availability', '')}\n"
            f"Treats: {d.get('treats', '')}"
        ))
        for d in bookable_doctors()
    ]
    embeddings = GoogleGenerativeAIEmbeddings(
        model="gemini-embedding-001", google_api_key=os.getenv("GOOGLE_API_KEY")
    )
    # k = every doctor, so "list all doctors" never drops anyone
    return FAISS.from_documents(docs, embeddings).as_retriever(search_kwargs={"k": max(5, len(docs))})


# ============================================================
# 2. Appointment table (CSV)
# ============================================================
def load_appointments() -> pd.DataFrame:
    """Read the slot table and top it up: every bookable doctor gets slots for the next 7 days."""
    if os.path.exists(APPOINTMENT_FILE):
        df = pd.read_csv(
            APPOINTMENT_FILE,
            dtype={"time": str, "patient_name": str, "mobile": str},
            keep_default_na=False,          # empty cells stay "" (no NaN)
        )
        df["is_booked"] = df["is_booked"].astype(str).str.lower().eq("true")
    else:
        df = pd.DataFrame(columns=COLUMNS)

    existing = set(zip(df["doctor"], df["date"], df["time"]))
    today = datetime.now().date()
    new = [
        {"doctor": d["name"], "date": (today + timedelta(days=i)).strftime("%Y-%m-%d"), "time": t,
         "is_booked": False, "patient_name": "", "mobile": ""}
        for d in bookable_doctors() for i in range(DAYS_AHEAD) for t in TIMES
        if (d["name"], (today + timedelta(days=i)).strftime("%Y-%m-%d"), t) not in existing
    ]
    if new:
        df = pd.DataFrame(new) if df.empty else pd.concat([df, pd.DataFrame(new)], ignore_index=True)
        df["is_booked"] = df["is_booked"].astype(bool)
        save_appointments(df)
    return df


def save_appointments(df: pd.DataFrame):
    df.to_csv(APPOINTMENT_FILE, index=False)


def _find_doctors(df: pd.DataFrame, name: str) -> list:
    """Literal, case-insensitive match against bookable doctors. Returns every name that fits."""
    name = name.strip().lower()
    if not name:
        return []
    names = [d["name"] for d in bookable_doctors()]
    exact = [d for d in names if d.lower() == name]
    if exact:
        return exact
    return [d for d in names if name in d.lower() or d.lower() in name]


# ============================================================
# 3. Tools
# ============================================================
@tool
def list_doctors() -> str:
    """Retrieve and list all available doctor profiles from the hospital PDF (RAG)."""
    docs = get_retriever().invoke("list all doctors with their specialty and experience")
    content = "\n\n".join(d.page_content for d in docs)
    return f"Available Doctors:\n\n{content}\n\nPlease tell me the name of the doctor you want to visit."


@tool
def get_available_slots(doctor_name: str) -> str:
    """Get free (future) appointment slots for a doctor, grouped by date, starting today."""
    df = load_appointments()
    matches = _find_doctors(df, doctor_name)
    if not matches:
        return f"No doctor found matching '{doctor_name}'. Please check the name."
    if len(matches) > 1:
        return f"Several doctors match '{doctor_name}': {', '.join(matches)}. Ask the patient which one."
    doctor = matches[0]

    free = df[(df["doctor"] == doctor) & (~df["is_booked"])].copy()
    free["when"] = pd.to_datetime(free["date"] + " " + free["time"])
    free = free[free["when"] > datetime.now()].sort_values("when")
    if free.empty:
        return f"Sorry, no free slots available for {doctor} in the next 7 days."

    lines, current = [f"Available slots for {doctor}:\n"], None
    for _, row in free.iterrows():
        if row["date"] != current:
            current = row["date"]
            lines.append(f"\n📅 {current}:")
        lines.append(f"  • {row['time']}")
    first = free.iloc[0]
    lines.append(f"\nPlease reply with the date and time you prefer (example: {first['date']} {first['time']})")
    return "\n".join(lines)


@tool
def book_appointment(doctor_name: str, date: str, time: str, patient_name: str, mobile: str) -> str:
    """Book an appointment by writing patient details into the appointment table.
    date format YYYY-MM-DD, time format HH:MM (24h)."""
    df = load_appointments()
    matches = _find_doctors(df, doctor_name)
    if len(matches) != 1:
        return f"Could not identify a single doctor for '{doctor_name}'. Please confirm the doctor's full name."
    doctor = matches[0]

    date, time = date.strip(), time.strip()
    if re.fullmatch(r"\d:\d{2}", time):
        time = "0" + time
    patient_name, mobile = patient_name.strip(), mobile.strip()
    if not patient_name or not mobile:
        return "Patient name and mobile number are both required."

    mask = (
        (df["doctor"] == doctor) & (df["date"] == date)
        & (df["time"] == time) & (~df["is_booked"])
    )
    if not mask.any():
        return f"Sorry, the slot {date} {time} for {doctor} is not available or already booked."

    df.loc[mask, ["is_booked", "patient_name", "mobile"]] = [True, patient_name, mobile]
    save_appointments(df)
    return (
        f"✅ Appointment successfully booked!\n"
        f"Doctor   : {doctor}\nDate     : {date}\nTime     : {time}\n"
        f"Patient  : {patient_name}\nMobile   : {mobile}\n\n"
        f"Please arrive 10 minutes early. Thank you!"
    )


# ============================================================
# 4. Agent
# ============================================================
SYSTEM_PROMPT = """You are a friendly and professional medical appointment booking assistant for a hospital.

Your goal is to help patients book appointments smoothly.

{context}

Follow this conversation flow:
1. Greet the patient warmly and introduce yourself as the appointment assistant.
2. Call the list_doctors tool and show the doctor profiles.
3. Ask which doctor they want to visit.
   (If the CONTEXT above says a doctor was already chosen, skip steps 2 and 3.)
4. Once they choose a doctor, call get_available_slots with that doctor name.
5. Show the free slots (date + time). If today has none, the tool already looks at next days.
6. When the patient selects a date and time, ask for their full name and mobile number.
7. After receiving name and mobile, call book_appointment with all details.
8. Confirm the booking politely.

Be concise, polite, and helpful. Always use the tools when needed. Never invent doctor names or slots.
Do not diagnose or give medical advice.
"""


@lru_cache(maxsize=1)
def get_llm():
    return ChatGroq(model="openai/gpt-oss-120b", temperature=0, api_key=os.getenv("GROQ_API_KEY"))


@lru_cache(maxsize=1)
def get_agent_executor() -> AgentExecutor:
    tools = [list_doctors, get_available_slots, book_appointment]
    prompt = ChatPromptTemplate.from_messages([
        ("system", SYSTEM_PROMPT),
        MessagesPlaceholder(variable_name="chat_history"),
        ("human", "{input}"),
        MessagesPlaceholder(variable_name="agent_scratchpad"),
    ])
    agent = create_tool_calling_agent(get_llm(), tools, prompt)
    return AgentExecutor(agent=agent, tools=tools, verbose=True, return_intermediate_steps=True)


def build_context(selected_doctor: str = "", symptoms=None, suggested=None) -> str:
    """Text injected into the system prompt when the suggestion bot picked the doctor."""
    if not selected_doctor:
        return ""
    parts = ["CONTEXT: The patient was referred to you by our symptom-checker chatbot."]
    if symptoms:
        parts.append(f"Reported symptoms: {', '.join(symptoms)}.")
    if suggested:
        parts.append(f"Recommended doctors: {', '.join(suggested)}.")
    parts.append(
        f"The patient chose {selected_doctor}. Greet briefly, then immediately "
        f"call get_available_slots for {selected_doctor}."
    )
    return " ".join(parts)


def run_appointment_turn(history: list, user_text: str, context: str = ""):
    """One agent turn. Returns (reply_text, booking_confirmed)."""
    result = get_agent_executor().invoke(
        {"input": user_text, "chat_history": history, "context": context}
    )
    booked = any(
        getattr(action, "tool", "") == "book_appointment" and str(obs).startswith("✅")
        for action, obs in result.get("intermediate_steps", [])
    )
    return result["output"], booked