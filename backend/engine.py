"""
Guided triage engine (no free text, no LLM).

Flow  : age -> area(s) -> symptoms for each chosen area -> associated symptoms
        -> duration -> severity.   (always at least 6 questions)
Safety: any red-flag option stops the flow and shows an emergency message.
Policy: doctors come ONLY from doctors.csv, and only doctors whose qualification
        satisfies policy.json are ever eligible to be suggested.
"""

import json
import re
from pathlib import Path
    
import pandas as pd

BASE = Path(__file__).parent

DISCLAIMER = (
    "This is a suggestion to help you choose a doctor, not a medical diagnosis. "
    "If you feel worse, please contact a doctor directly."
)
EMERGENCY_MSG = (
    "**Some of the things you selected can be serious.** Please go to the nearest "
    "emergency room or call your local emergency number (112 in India) right now, "
    "instead of waiting for an appointment."
)
NO_MATCH_MSG = (
    "We could not find a suitable doctor in our list for your answers. "
    "Please contact our reception desk and they will guide you."
)


# --------------------------------------------------------------- loading ----
def load_bank() -> dict:
    return json.loads((BASE / "questions.json").read_text(encoding="utf-8"))


def load_policy() -> dict:
    return json.loads((BASE / "policy.json").read_text(encoding="utf-8"))


def load_doctors() -> pd.DataFrame:
    return pd.read_csv(BASE / "doctors.csv", dtype=str).fillna("")


def _has(text: str, phrase: str) -> bool:
    """Whole-word / whole-phrase match, case-insensitive."""
    pattern = r"(?<!\w)" + re.escape(phrase.lower()) + r"(?!\w)"
    return re.search(pattern, text.lower()) is not None


# ------------------------------------------------------------------ flow ----
def _age(answers: dict):
    value = answers.get("age")
    return value[0] if value else None


def sequence(answers: dict) -> list[str]:
    """All step ids for this patient, in order (grows with number of areas)."""
    seq = ["age", "area"]
    seq += [f"sym:{a}" for a in answers.get("area", [])]
    seq += ["associated", "duration", "severity"]
    return seq


def next_step_id(answers: dict):
    for step_id in sequence(answers):
        if step_id not in answers:
            return step_id
    return None


def get_step(bank: dict, step_id: str, answers: dict) -> dict:
    age = _age(answers)
    if step_id.startswith("sym:"):
        raw = bank["symptoms"][step_id.split(":", 1)[1]]
    else:
        raw = bank[step_id]

    options = [
        o for o in raw["options"] if not o.get("only_age") or o["only_age"] == age
    ]
    if step_id == "associated":  # don't re-ask what they already selected
        taken = {i for k, v in answers.items() if k.startswith("sym:") for i in v}
        options = [o for o in options if o["id"] not in taken]

    return {
        "id": step_id,
        "question": raw["question"],
        "multi": raw.get("multi", True),
        "options": options,
    }


def validate(step: dict, picked: list[str]):
    if not picked:
        return "Please select at least one option to continue."
    exclusive = {o["id"] for o in step["options"] if o.get("exclusive")}
    if len(picked) > 1 and exclusive & set(picked):
        return "Please choose either your symptoms or 'None of these', not both."
    return None


def red_flags(step: dict, picked: list[str]) -> list[str]:
    return [o["label"] for o in step["options"] if o["id"] in picked and o.get("red_flag")]


# ------------------------------------------------------------- symptoms ----
def collect_symptoms(bank: dict, answers: dict) -> list[dict]:
    """Specific symptoms (2 pts), associated symptoms (1 pt), body area (1 pt)."""
    found, seen = [], set()

    def add(opt, points, kind):
        if opt["id"] in seen or not opt.get("keywords"):
            return
        seen.add(opt["id"])
        found.append(
            {"id": opt["id"], "label": opt["label"], "keywords": opt["keywords"],
             "points": points, "kind": kind}
        )

    for step_id, picked in answers.items():
        if step_id.startswith("sym:"):
            for o in get_step(bank, step_id, answers)["options"]:
                if o["id"] in picked:
                    add(o, 2, "symptom")
    if "associated" in answers:
        for o in get_step(bank, "associated", answers)["options"]:
            if o["id"] in answers["associated"]:
                add(o, 1, "symptom")
    for o in get_step(bank, "area", answers)["options"]:
        if o["id"] in answers.get("area", []):
            add(o, 1, "area")
    return found


def notes(answers: dict) -> list[str]:
    out = []
    if "severe" in answers.get("severity", []):
        out.append("You described the problem as severe, so please try to see the doctor as early as possible.")
    if "over_month" in answers.get("duration", []):
        out.append("This has lasted more than a month, so please do not delay the visit.")
    return out


# --------------------------------------------------------------- doctors ----
def ineligible_reason(doctor: dict, policy: dict, age) -> str | None:
    """None means the doctor MAY be suggested. Otherwise says why not."""
    spec = doctor["specialization"].strip()
    edu = doctor["education"]
    rules = {k.lower(): v for k, v in policy["qualification_rules"].items()}

    if spec.lower() not in rules:
        return f"specialization '{spec}' is not defined in policy.json"
    for degree in policy["required_for_all"]:
        if not _has(edu, degree):
            return f"qualification is missing required '{degree.upper()}'"
    needed = rules[spec.lower()]
    if needed and not any(_has(edu, n) for n in needed):
        return f"qualification does not show {spec} training (needs one of: {', '.join(needed)})"
    child_only = [s.lower() for s in policy.get("child_only_specializations", [])]
    if spec.lower() in child_only and age != "child":
        return "child-only specialist, patient is not a child"
    return None


def qual_rank(education: str) -> int:
    """Tie-breaker: super-specialty > postgraduate > diploma > MBBS only."""
    if _has(education, "dm") or _has(education, "mch"):
        return 3
    if any(_has(education, d) for d in ("md", "ms", "dnb")):
        return 2
    if _has(education, "diploma"):
        return 1
    return 0


def _keyword_score(items: list[str], keyword: str) -> float:
    """1.0 if the doctor lists exactly this condition, 0.5 if it only appears inside one."""
    if keyword.lower() in items:
        return 1.0
    if any(_has(item, keyword) for item in items):
        return 0.5
    return 0.0


def recommend(bank: dict, policy: dict, doctors: pd.DataFrame, answers: dict) -> dict:
    age = _age(answers)
    symptoms = collect_symptoms(bank, answers)
    eligible = [
        d for d in doctors.to_dict("records") if ineligible_reason(d, policy, age) is None
    ]

    ranked = []
    for d in eligible:
        items = [t.strip().lower() for t in re.split(r"[;,]", d["treats"]) if t.strip()]
        score, matched = 0.0, []
        for s in symptoms:
            part = sum(_keyword_score(items, k) for k in s["keywords"])
            if part > 0:
                score += s["points"] * part
                if s["kind"] == "symptom":
                    matched.append(s["label"])
        reason = ("Treats: " + ", ".join(matched)) if matched else ""
        cp = policy["child_priority"]
        if age == "child" and d["specialization"].lower() == cp["specialization"].lower():
            score += cp["bonus"]
            reason = (reason + "; " if reason else "") + "Child specialist"
        if score > 0:
            ranked.append({**d, "score": score, "reason": reason})

    ranked.sort(key=lambda r: (-r["score"], -qual_rank(r["education"]), r["name"]))
    if ranked:
        cutoff = ranked[0]["score"] * policy["min_relative_score"]
        ranked = [r for r in ranked if r["score"] >= cutoff][: policy["max_doctors"]]
    else:  # nothing matched: only the fallback specialization, still from the list
        fb = policy["fallback_specialization"].lower()
        ranked = [
            {**d, "score": 0.0, "reason": "No specific match, so a general physician is the right first visit"}
            for d in eligible if d["specialization"].lower() == fb
        ][: policy["max_doctors"]]

    return {
        "symptoms": [s["label"] for s in symptoms if s["kind"] == "symptom"],
        "doctors": ranked,
        "notes": notes(answers),
        "no_match": not ranked,
    }


def coverage_report(bank: dict, policy: dict, doctors: pd.DataFrame) -> dict:
    """Admin helper: finds mismatches between the question bank and the doctor list."""
    records = doctors.to_dict("records")
    bad = {}
    for d in records:
        reasons = {ineligible_reason(d, policy, a) for a in ("child", "adult")}
        if None not in reasons:
            bad[d["name"]] = sorted(r for r in reasons if r)[0]
    ok_items = []
    for d in records:
        if d["name"] not in bad:
            ok_items += [t.strip().lower() for t in re.split(r"[;,]", d["treats"]) if t.strip()]

    options = [o for g in bank["symptoms"].values() for o in g["options"]]
    options += bank["associated"]["options"]
    unmatched = sorted(
        {f"{o['label']} -> '{k}'" for o in options for k in o.get("keywords", [])
         if not any(_has(item, k) for item in ok_items)}
    )
    return {"never_suggested_doctors": bad, "keywords_no_doctor_treats": unmatched}