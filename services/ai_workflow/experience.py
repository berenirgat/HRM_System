"""Local language processing for the HR Copilot and engagement surveys."""

import re


INTENTS = {
    "benefits": {"benefits", "benefit", "insurance", "pension", "meal", "enroll", "enrollment"},
    "payroll": {"pay", "paid", "payslip", "payslips", "payroll", "salary", "deductions", "gross", "net"},
    "leave": {"leave", "vacation", "holiday", "pto", "absence", "time off"},
    "policy": {"policy", "policies", "handbook", "rules", "remote", "hybrid", "flexible", "documents"},
}

POLICIES = {
    "leave": "Submit a leave request in Employee Self-Service. A manager or HR reviews it, and Core HR checks available days for paid leave.",
    "payroll": "Employee Self-Service shows your published payslips, including gross pay, deductions and net pay. Contact payroll about corrections.",
    "benefits": "Core HR lists the active benefit plans. Contact HR to confirm eligibility or request enrollment.",
    "policy": "Nexus HRM records onsite, remote, hybrid and flexible-hours work arrangements. Confirm working hours and exceptions with your manager. Use Employee Self-Service to manage your personnel document records.",
}


def copilot_intent(question: str) -> str:
    words = set(re.findall(r"[a-z]+", question.lower()))
    if "time off" in question.lower():
        words.add("time off")
    matches = {topic: len(words & keywords) for topic, keywords in INTENTS.items()}
    priority = ("benefits", "payroll", "leave", "policy")
    return max(priority, key=matches.get) if any(matches.values()) else "unknown"


POSITIVE = set("appreciate appreciated enjoyable excellent good great happy helpful improved love positive satisfied supportive useful".split())
NEGATIVE = set("angry bad difficult disappointed dissatisfied frustrating hate poor stressed terrible unhappy unhelpful worse workload".split())
NEGATIONS = {"no", "not", "never", "hardly"}


def sentiment(comment: str) -> str:
    score = 0
    history: list[str] = []
    for word in re.findall(r"[a-z]+|[.!?;,]", re.sub(r"n['’]t\b", " not", comment.lower())):
        if word in ".!?;,":
            history.clear()
            continue
        weight = int(word in POSITIVE) - int(word in NEGATIVE)
        score += -weight if NEGATIONS.intersection(history[-3:]) else weight
        history.append(word)
    if score > 0:
        return "positive"
    if score < 0:
        return "negative"
    return "neutral"


def document_type(title: str) -> str:
    words = set(re.findall(r"[a-z]+", title.lower()))
    categories = {
        "CONTRACT": {"contract", "agreement"},
        "CERTIFICATE": {"certificate", "certification", "diploma", "transcript"},
        "IDENTITY": {"passport", "identity"},
        "PAYROLL": {"payslip", "payroll", "salary"},
    }
    matches = [category for category, keywords in categories.items() if words & keywords]
    return matches[0] if len(matches) == 1 else "OTHER"
