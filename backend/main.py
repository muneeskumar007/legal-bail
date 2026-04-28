from fastapi import FastAPI, HTTPException, Depends, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional
import google.generativeai as genai
import os, json, re
from dotenv import load_dotenv

load_dotenv()

genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
model = genai.GenerativeModel("gemini-1.5-flash")

app = FastAPI(title="LegalOne AI API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── State grant rates for IPC 302 (from NJDG data, %) ──
STATE_GRANT_RATES = {
    "kerala": 71, "delhi": 68, "tamilnadu": 67, "maharashtra": 65,
    "karnataka": 63, "gujarat": 61, "wb": 55, "rajasthan": 52,
    "up": 48, "bihar": 43, "jharkhand": 41, "mp": 46,
}
NATIONAL_AVG = 61

# ── Offence severity weights ──
OFFENCE_SEVERITY = {
    "ipc302": 80, "ipc376": 75, "ipc307": 60,
    "ndps": 55,   "ipc420": 35, "ipc379": 20,
}

SIMILAR_CASES_DB = {
    "bihar_denied": [
        {"name": "State vs. Suresh Yadav",    "meta": "IPC 302 · Varanasi, UP · 2024 · Unrepresented", "outcome": "denied",  "score": 78},
        {"name": "State vs. Mahesh Paswan",   "meta": "IPC 302 · Patna, Bihar · 2023 · Unrepresented", "outcome": "denied",  "score": 72},
        {"name": "State vs. Ravi Shankar",    "meta": "IPC 302 · Delhi · 2024 · Senior advocate",      "outcome": "granted", "score": 21},
        {"name": "State vs. Anand Verma",     "meta": "IPC 302 · Kerala · 2024 · No prior record",     "outcome": "granted", "score": 18},
        {"name": "State vs. Deepak Singh",    "meta": "IPC 302 · Bihar · 2023 · Represented",          "outcome": "granted", "score": 35},
    ],
    "delhi_granted": [
        {"name": "State vs. Rajiv Batra",     "meta": "IPC 302 · Delhi · 2024 · Represented",          "outcome": "granted", "score": 20},
        {"name": "State vs. Priya Nair",      "meta": "IPC 302 · Kerala · 2024 · No prior record",     "outcome": "granted", "score": 17},
        {"name": "State vs. Kiran Shah",      "meta": "IPC 302 · Mumbai · 2024 · Represented",         "outcome": "granted", "score": 25},
        {"name": "State vs. Rohit Tomar",     "meta": "IPC 302 · Delhi · 2023 · Unrepresented",        "outcome": "denied",  "score": 69},
        {"name": "State vs. Ajay Gupta",      "meta": "IPC 302 · Delhi · 2022 · Represented",          "outcome": "granted", "score": 23},
    ],
    "default": [
        {"name": "State vs. Ram Prasad",      "meta": "IPC 302 · UP · 2024 · Unrepresented",           "outcome": "denied",  "score": 65},
        {"name": "State vs. Meena Kumari",    "meta": "IPC 302 · Bihar · 2023",                        "outcome": "denied",  "score": 70},
        {"name": "State vs. Arjun Das",       "meta": "IPC 302 · Kerala · 2024 · Represented",         "outcome": "granted", "score": 22},
        {"name": "State vs. Sunita Sharma",   "meta": "IPC 302 · Delhi · 2024 · Senior advocate",      "outcome": "granted", "score": 19},
        {"name": "State vs. Vikram Singh",    "meta": "IPC 302 · Maharashtra · 2023",                  "outcome": "granted", "score": 30},
    ]
}


class AnalyseRequest(BaseModel):
    text: str
    state: Optional[str] = ""
    offence: Optional[str] = "ipc302"
    lawyer: Optional[bool] = False
    prior_record: Optional[bool] = False


class SimulateRequest(BaseModel):
    state: str
    lawyer: str       # "no" | "yes" | "senior"
    prior_record: str # "yes" | "no"
    socio: str        # "low" | "middle" | "high"
    offence: Optional[str] = "ipc302"


def compute_bias_score(state: str, offence: str, lawyer: bool, prior_record: bool) -> dict:
    state_key = state.lower().replace(" ", "")
    district_rate = STATE_GRANT_RATES.get(state_key, NATIONAL_AVG)
    offence_weight = OFFENCE_SEVERITY.get(offence, 50)
    regional_bias  = max(0, NATIONAL_AVG - district_rate)
    repr_bias      = 30 if not lawyer else 5
    record_bias    = 15 if prior_record else 0
    offence_bias   = int(offence_weight * 0.2)
    raw = regional_bias * 0.35 + repr_bias * 0.40 + record_bias * 0.15 + offence_bias * 0.10
    score = min(100, max(0, int(raw * 2.5)))

    if score >= 60:
        level = "high"
    elif score >= 30:
        level = "mid"
    else:
        level = "low"

    factors = [
        {"name": "Legal representation",   "val": repr_bias * 2,      "direction": "negative" if not lawyer else "positive"},
        {"name": "Offence severity",        "val": offence_weight,      "direction": "negative"},
        {"name": "Prior criminal record",   "val": record_bias * 3,     "direction": "negative" if prior_record else "positive"},
        {"name": "Regional pattern",        "val": min(80, regional_bias * 2), "direction": "negative" if regional_bias > 5 else "positive"},
        {"name": "Custody / flight risk",   "val": 30,                  "direction": "neutral"},
    ]
    factors = sorted(factors, key=lambda x: x["val"], reverse=True)

    return {
        "score": score,
        "level": level,
        "district_rate": district_rate,
        "national_rate": NATIONAL_AVG,
        "regional_bias_pct": regional_bias,
        "factors": factors,
    }


def get_similar_cases(state: str, outcome: str) -> list:
    state_key = state.lower().replace(" ", "")
    if state_key == "bihar" and outcome == "denied":
        return SIMILAR_CASES_DB["bihar_denied"]
    elif state_key == "delhi" and outcome == "granted":
        return SIMILAR_CASES_DB["delhi_granted"]
    return SIMILAR_CASES_DB["default"]


def call_gemini_explanation(case_text: str, bias_data: dict, outcome: str, state: str, offence: str) -> str:
    prompt = f"""You are LegalOne AI — a legal transparency tool for Indian advocates.

A bail case has been analysed. Here is the summary:

Case text excerpt: {case_text[:600]}

Analysis results:
- Outcome: {outcome}
- Bias score: {bias_data['score']}/100 ({bias_data['level']} bias)
- State/district grant rate: {bias_data['district_rate']}% vs national {bias_data['national_rate']}%
- Legal representation present: {not (bias_data['factors'][0]['val'] > 40)}
- Top factor: {bias_data['factors'][0]['name']} (weight: {bias_data['factors'][0]['val']}%)

Write a plain-language explanation of this bail decision in exactly 3 sentences:
1. What happened and what the court decided
2. What factors drove the decision most (reference the bias score if high)
3. How this compares to similar cases in this state/nationally

Rules:
- Write for an Indian advocate, not a judge
- Use plain English, no legal jargon
- If bias score > 60, mention the disparity clearly
- Be factual and objective, never judgmental about the accused
- Do NOT use bullet points, just 3 flowing sentences"""

    try:
        response = model.generate_content(prompt)
        return response.text.strip()
    except Exception as e:
        return f"This bail case resulted in a {outcome} decision. The analysis detected a bias score of {bias_data['score']}/100, primarily driven by {bias_data['factors'][0]['name'].lower()}. Compared to similar cases nationally, the {state} district shows a {bias_data['district_rate']}% grant rate versus the national average of {bias_data['national_rate']}%."


def detect_outcome(text: str) -> str:
    text_lower = text.lower()
    granted_keywords = ["bail granted", "granted bail", "released on bail", "bail is allowed", "bail allowed"]
    denied_keywords  = ["bail denied", "denied bail", "bail rejected", "bail is refused", "bail refused", "remanded"]
    for kw in granted_keywords:
        if kw in text_lower:
            return "granted"
    for kw in denied_keywords:
        if kw in text_lower:
            return "denied"
    if "granted" in text_lower:
        return "granted"
    return "denied"


def extract_case_name(text: str) -> str:
    patterns = [
        r"(?:State|Republic)\s+vs?\.?\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)",
        r"(?:in the matter of|matter of)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)",
        r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)\s+vs?\.?\s+(?:State|Republic)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            name = match.group(1).strip()
            if len(name) > 3:
                return f"State vs. {name.title()}"
    return "State vs. Accused"


# ── Routes ──

@app.get("/")
def root():
    return {"status": "LegalOne AI API running", "version": "1.0.0"}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/analyse")
async def analyse(req: AnalyseRequest):
    if not req.text or len(req.text.strip()) < 20:
        raise HTTPException(status_code=400, detail="Case text too short. Please provide a bail order.")

    outcome    = detect_outcome(req.text)
    case_name  = extract_case_name(req.text)
    bias_data  = compute_bias_score(req.state or "unknown", req.offence or "ipc302", req.lawyer, req.prior_record)
    explanation = call_gemini_explanation(req.text, bias_data, outcome, req.state or "India", req.offence or "IPC 302")
    similar    = get_similar_cases(req.state or "", outcome)

    verdict_messages = {
        "high": f"High bias detected — This decision shows significant regional and representation bias. Similar cases in other states had a {bias_data['national_rate']}% bail grant rate. The identified bias factors are actionable in future bail applications.",
        "mid":  f"Moderate bias detected — Some regional and representation factors influenced this outcome. The {req.state or 'district'} grant rate of {bias_data['district_rate']}% is below the national average.",
        "low":  f"Low bias detected — This decision appears largely consistent with similar cases nationally. The key factors are merit-based, though systemic representation access remains worth noting.",
    }
    verdict_icons   = {"high": "🚨", "mid": "⚠️", "low": "✅"}
    verdict_levels  = {"high": "HIGH BIAS DETECTED", "mid": "MODERATE BIAS DETECTED", "low": "LOW BIAS DETECTED"}

    return {
        "case_name":       case_name,
        "outcome":         outcome,
        "bias_score":      bias_data["score"],
        "bias_level":      bias_data["level"],
        "verdict_icon":    verdict_icons[bias_data["level"]],
        "verdict_level":   verdict_levels[bias_data["level"]],
        "verdict_message": verdict_messages[bias_data["level"]],
        "explanation":     explanation,
        "factors":         bias_data["factors"],
        "district_rate":   bias_data["district_rate"],
        "national_rate":   bias_data["national_rate"],
        "regional_bias":   f"+{bias_data['regional_bias_pct']}%" if bias_data['regional_bias_pct'] > 0 else "Avg",
        "repr_bias":       "2.4×" if not req.lawyer else "1.0×",
        "similar_cases":   similar,
        "state":           req.state or "Unknown",
        "offence":         req.offence or "ipc302",
    }


@app.post("/simulate")
async def simulate(req: SimulateRequest):
    state_rates   = {"bihar": 43, "up": 48, "wb": 55, "maharashtra": 65, "karnataka": 63, "tamilnadu": 67, "delhi": 68, "kerala": 71}
    lawyer_bonus  = {"no": 0, "yes": 18, "senior": 28}
    record_penalty = {"yes": -12, "no": 0}
    socio_bonus   = {"low": -5, "middle": 2, "high": 8}

    base = state_rates.get(req.state.lower(), 55)
    prob = base + lawyer_bonus.get(req.lawyer, 0) + record_penalty.get(req.prior_record, 0) + socio_bonus.get(req.socio, 0)
    prob = min(95, max(5, prob))

    if prob >= 60:
        outlook = "likely_granted"
        label   = "Likely granted"
    elif prob >= 40:
        outlook = "uncertain"
        label   = "Uncertain"
    else:
        outlook = "likely_denied"
        label   = "Likely denied"

    breakdown = {
        "base_rate":        base,
        "lawyer_effect":    lawyer_bonus.get(req.lawyer, 0),
        "record_effect":    record_penalty.get(req.prior_record, 0),
        "socio_effect":     socio_bonus.get(req.socio, 0),
        "final_probability": prob,
    }

    prompt = f"""In one sentence, explain why a bail probability of {prob}% in {req.state} for an accused 
    {'with' if req.lawyer != 'no' else 'without'} a lawyer, {'with' if req.prior_record == 'yes' else 'without'} prior record 
    is {'higher' if prob > 55 else 'lower'} than average. Be specific and factual."""

    try:
        sim_explanation = model.generate_content(prompt).text.strip()
    except:
        sim_explanation = f"The estimated bail probability is {prob}% based on state base rate of {base}%, representation effect of {lawyer_bonus.get(req.lawyer,0)}%, and record effect of {record_penalty.get(req.prior_record,0)}%."

    return {
        "probability":   prob,
        "outlook":       outlook,
        "label":         label,
        "breakdown":     breakdown,
        "explanation":   sim_explanation,
    }


@app.get("/dashboard/stats")
async def dashboard_stats():
    return {
        "state_rates": [
            {"state": "Kerala",        "rate": 71, "bias": 11},
            {"state": "Delhi",         "rate": 68, "bias": 18},
            {"state": "Tamil Nadu",    "rate": 67, "bias": 20},
            {"state": "Maharashtra",   "rate": 65, "bias": 28},
            {"state": "Karnataka",     "rate": 63, "bias": 32},
            {"state": "West Bengal",   "rate": 55, "bias": 44},
            {"state": "Uttar Pradesh", "rate": 48, "bias": 61},
            {"state": "Bihar",         "rate": 43, "bias": 74},
        ],
        "representation_impact": [
            {"label": "Senior advocate",  "rate": 82},
            {"label": "Lawyer present",   "rate": 71},
            {"label": "Legal aid lawyer", "rate": 58},
            {"label": "No lawyer",        "rate": 38},
        ],
        "national_avg": NATIONAL_AVG,
    }
