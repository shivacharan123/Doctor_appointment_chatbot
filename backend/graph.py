"""
LangGraph orchestration
=======================

              "I know my doctor"
   ┌────────┐ ─────────────────────────────▶ ┌─────────────┐
   │ router │                                │ appointment │
   └────────┘ ──┐                            └─────────────┘
                │ "not sure"                        ▲
                ▼                                   │ "Book Dr. X"
          ┌────────────┐ ───────────────────────────┘
          │ suggestion │
          └────────────┘

Every user action (button click / typed text) is ONE graph invocation with an
`event`. The checkpointer keeps the state between invocations, and the entry
conditional edge sends the event to whichever bot is currently `active`.
The Streamlit frontend is a dumb renderer of `transcript` + `ui`.

Events
------
  {"type": "start"}                       first run -> router greets
  {"type": "choice", "value": "know"|"unsure"}   router buttons
  {"type": "text",   "value": str}        typed text (router or appointment chat)
  {"type": "answer", "value": [ids]}      suggestion question submitted
  {"type": "back"}                        suggestion: undo last answer
  {"type": "pick_doctor", "value": name}  suggestion -> appointment hand-off
  {"type": "goto", "value": "suggest"|"appointment"}  switch bot explicitly
  {"type": "enter", ...}                  internal: router -> next bot
"""
import logging
from functools import lru_cache
from typing import TypedDict

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

import appointment_bot as appt
import engine

log = logging.getLogger(__name__)


class BotState(TypedDict, total=False):
    event: dict            # the event being processed
    active: str            # "router" | "suggest" | "appointment"
    transcript: list       # what the UI shows (list of message dicts)
    ui: dict               # which widget the UI should render next
    # --- suggestion bot ---
    answers: dict          # step_id -> [option ids]
    order: list            # step ids in the order answered
    emergency: list        # red-flag labels (None if none)
    symptoms: list
    suggested_doctors: list
    # --- appointment bot ---
    selected_doctor: str
    agent_history: list    # LangChain messages for the agent
    booked: bool


@lru_cache(maxsize=1)
def _data():
    return engine.load_bank(), engine.load_policy(), engine.load_doctors()


def _say(role: str, content: str, **extra) -> dict:
    return {"role": role, "kind": "text", "content": content, **extra}


# =====================================================================
# Node 1: ROUTER  (decides which bot to use)
# =====================================================================
WELCOME = (
    "Hi! 👋 I'm the clinic assistant. Do you already know which doctor you'd like "
    "to see, or would you like help choosing one?"
)
CHOICE_LABELS = {
    "know": "I know which doctor I want to see",
    "unsure": "I'm not sure which doctor to see",
}
CLASSIFY_PROMPT = """You route patients at a clinic. Read the patient's message and answer with ONE word:
KNOW    - the patient already knows the doctor or specialty they want (names a doctor/specialty, e.g. "I want Dr. Sharma", "I need a cardiologist").
UNSURE  - the patient doesn't know who to see, or describes symptoms/problems and wants guidance.
UNCLEAR - anything else (e.g. just "book appointment", greetings).
Patient message: {text}
Answer:"""


def classify_intent(text: str) -> str:
    """Free-text -> 'know' | 'unsure' | 'unclear' (LLM, with a safe fallback)."""
    try:
        out = appt.get_llm().invoke(CLASSIFY_PROMPT.format(text=text)).content.strip().upper()
    except Exception:
        log.exception("intent classification failed")
        return "unclear"
    if "UNSURE" in out:
        return "unsure"
    if "KNOW" in out:
        return "know"
    return "unclear"


def router_node(state: BotState):
    ev = state.get("event", {})
    transcript = list(state.get("transcript") or [])

    if ev.get("type") == "start" or not transcript:
        transcript.append(_say("assistant", WELCOME))
        return {"active": "router", "transcript": transcript, "ui": {"kind": "router"}}

    seed = None
    if ev.get("type") == "choice":
        intent = ev.get("value")
        transcript.append(_say("user", CHOICE_LABELS.get(intent, str(intent))))
    elif ev.get("type") == "text":
        text = ev.get("value", "")
        transcript.append(_say("user", text))
        intent = classify_intent(text)
        if intent == "know":
            seed = text          # let the appointment agent see what they asked for
    else:
        return {"ui": {"kind": "router"}}

    if intent == "know":
        transcript.append(_say("assistant", "Great! Let me connect you to our appointment assistant. 📅"))
        return {"active": "appointment", "transcript": transcript,
                "event": {"type": "enter", "seed": seed}}
    if intent == "unsure":
        transcript.append(_say("assistant", "No problem! I'll ask a few quick questions and suggest the right doctor. 🩺"))
        return {"active": "suggest", "transcript": transcript, "event": {"type": "enter"}}

    transcript.append(_say("assistant", "I couldn't quite tell — please pick one of the options below."))
    return {"active": "router", "transcript": transcript, "ui": {"kind": "router"}}


# =====================================================================
# Node 2: SUGGESTION  (click-only symptom questionnaire, uses engine.py)
# =====================================================================
def _question_ui(answers: dict, error: str = None) -> dict:
    current = engine.next_step_id(answers)
    if current is None:
        return {"kind": "none"}
    bank, _, _ = _data()
    step = engine.get_step(bank, current, answers)
    return {
        "kind": "question",
        "step_id": current,
        "question": step["question"],
        "multi": bool(step["multi"]),
        "options": [{"id": o["id"], "label": o["label"]} for o in step["options"]],
        "index": len(answers) + 1,
        "total": len(engine.sequence(answers)),
        "error": error,
    }


def suggestion_node(state: BotState):
    bank, policy, doctors = _data()
    ev = state.get("event", {})
    etype = ev.get("type")
    transcript = list(state.get("transcript") or [])
    answers = dict(state.get("answers") or {})
    order = list(state.get("order") or [])

    # ---- (re)start the questionnaire ----
    if etype in ("enter", "goto"):
        return {"active": "suggest", "answers": {}, "order": [], "emergency": None,
                "symptoms": [], "suggested_doctors": [], "selected_doctor": "",
                "transcript": transcript, "ui": _question_ui({})}

    # ---- Back: undo the last answered question ----
    if etype == "back":
        if not order:
            return {"ui": _question_ui(answers)}
        while transcript and transcript[-1].get("kind") in ("result", "emergency"):
            transcript.pop()
        last = order.pop()
        answers.pop(last, None)
        while transcript and transcript[-1].get("step") == last:
            transcript.pop()
        return {"answers": answers, "order": order, "emergency": None, "symptoms": [],
                "suggested_doctors": [], "transcript": transcript, "ui": _question_ui(answers)}

    # ---- answer submitted ----
    if etype == "answer" and not state.get("emergency"):
        current = engine.next_step_id(answers)
        if current is not None:
            step = engine.get_step(bank, current, answers)
            picked = ev.get("value") or []
            error = engine.validate(step, picked)
            if error:
                return {"ui": _question_ui(answers, error=error)}

            flags = engine.red_flags(step, picked)
            answers[current] = picked
            order.append(current)

            step = engine.get_step(bank, current, answers)      # same as the original display
            labels = {o["id"]: o["label"] for o in step["options"]}
            transcript.append(_say("assistant", step["question"], step=current))
            transcript.append(_say("user", ", ".join(labels[i] for i in picked if i in labels), step=current))

            if flags:
                transcript.append({"role": "assistant", "kind": "emergency", "data": list(flags)})
                return {"answers": answers, "order": order, "emergency": list(flags),
                        "transcript": transcript, "ui": {"kind": "none"}}

            if engine.next_step_id(answers) is None:             # questionnaire finished
                result = engine.recommend(bank, policy, doctors, answers)
                transcript.append({"role": "assistant", "kind": "result", "data": result})
                names = [] if result.get("no_match") else [d["name"] for d in result.get("doctors", [])]
                return {"answers": answers, "order": order, "emergency": None,
                        "symptoms": list(result.get("symptoms") or []), "suggested_doctors": names,
                        "transcript": transcript, "ui": {"kind": "booking_offer", "doctors": names}}

            return {"answers": answers, "order": order, "transcript": transcript,
                    "ui": _question_ui(answers)}

    return {"ui": state.get("ui") or _question_ui(answers)}


# =====================================================================
# Node 3: APPOINTMENT  (LLM agent + tools from appointment_bot.py)
# =====================================================================
def appointment_node(state: BotState):
    ev = state.get("event", {})
    etype = ev.get("type")
    transcript = list(state.get("transcript") or [])
    history = list(state.get("agent_history") or [])
    selected = state.get("selected_doctor") or ""
    booked_before = state.get("booked", False)

    if etype == "pick_doctor":                       # hand-off from the suggestion bot
        selected, history, booked_before = ev["value"], [], False
        user_text = f"I'd like to book an appointment with {selected}."
        transcript.append(_say("user", f"📅 Book with {selected}"))
    elif etype in ("enter", "goto"):                 # patient already knows the doctor
        selected, history, booked_before = "", [], False
        user_text = ev.get("seed") or "Hello, I want to book a doctor appointment."
    elif etype == "text":
        user_text = ev.get("value", "")
        transcript.append(_say("user", user_text))
    else:
        return {"ui": state.get("ui") or {"kind": "chat"}}

    context = appt.build_context(selected, state.get("symptoms"), state.get("suggested_doctors"))
    try:
        reply, booked_now = appt.run_appointment_turn(history, user_text, context)
        history += [HumanMessage(content=user_text), AIMessage(content=reply)]
    except Exception as exc:
        log.exception("appointment agent failed")
        reply, booked_now = f"Sorry, something went wrong on my side ({type(exc).__name__}). Please try again.", False

    transcript.append(_say("assistant", reply))
    booked = booked_before or booked_now
    return {
        "active": "appointment", "selected_doctor": selected, "agent_history": history,
        "transcript": transcript, "booked": booked,
        "ui": {"kind": "chat", "booked": booked,
               "can_suggest": not state.get("suggested_doctors") and not booked},
    }


# =====================================================================
# Wiring
# =====================================================================
def route_event(state: BotState) -> str:
    """Entry edge: pick the node that should handle the incoming event."""
    ev = state.get("event", {})
    etype, value = ev.get("type"), ev.get("value")
    to_node = {"suggest": "suggestion", "appointment": "appointment"}
    if etype == "pick_doctor":
        return "appointment"
    if etype == "goto":
        return to_node.get(value, "router")
    return to_node.get(state.get("active"), "router")


def after_router(state: BotState) -> str:
    return {"suggest": "suggestion", "appointment": "appointment"}.get(state.get("active"), "end")


def build_graph(checkpointer=None):
    g = StateGraph(BotState)
    g.add_node("router", router_node)
    g.add_node("suggestion", suggestion_node)
    g.add_node("appointment", appointment_node)

    g.add_conditional_edges(START, route_event,
                            {"router": "router", "suggestion": "suggestion", "appointment": "appointment"})
    g.add_conditional_edges("router", after_router,
                            {"suggestion": "suggestion", "appointment": "appointment", "end": END})
    g.add_edge("suggestion", END)
    g.add_edge("appointment", END)
    # MemorySaver = in-process memory. Swap for SqliteSaver/PostgresSaver to survive restarts.
    return g.compile(checkpointer=checkpointer or MemorySaver())