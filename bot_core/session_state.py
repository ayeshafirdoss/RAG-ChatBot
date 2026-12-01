"""Extract structured session state from voice call transcripts for multi-step flows."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

VALID_BRANCHES = ("bogulkunta", "miyapur", "necklace road")

APPOINTMENT_WORKFLOW_RULES = (
    "WORKFLOW RULES (critical — follow every turn):\n"
    "- Use COLLECTED BOOKING INFORMATION below; do NOT re-ask for fields already captured.\n"
    "- Ask only ONE next missing field in order: patient type → mobile/MR → branch → doctor/department → confirm.\n"
    "- If the caller says hello mid-call, do NOT restart the greeting; continue where you left off.\n"
    "- Hospital departments, doctors, and branches in the system prompt are ALWAYS in scope.\n"
    "- Never say \"I don't have information about it\" during an active appointment booking.\n"
    "- When the caller asks to confirm, summarize all collected fields and ask yes/no.\n"
    "- Do not repeat collected details except in the final confirmation step."
)


def is_appointment_booking_bot(config) -> bool:
    prompt = (getattr(config, "resolved_system_prompt", None) or getattr(config, "system_prompt", None) or "").lower()
    return "appointment booking" in prompt or "book an appointment" in prompt


def _all_text(message_log: List[Dict[str, Any]]) -> str:
    parts = []
    for msg in message_log or []:
        content = " ".join(str(msg.get("content") or "").split())
        if content:
            parts.append(content)
    return "\n".join(parts)


def _find_patient_type(message_log: List[Dict[str, Any]]) -> Optional[str]:
    for msg in reversed(message_log or []):
        if (msg.get("role") or "").lower() != "user":
            continue
        lower = str(msg.get("content") or "").lower()
        if re.search(r"\bnew patient\b", lower) or re.search(r"\bi am new\b", lower) or re.search(r"\bi'm new\b", lower):
            return "new"
        if re.search(r"\bexisting patient\b", lower) or re.search(r"\bi am existing\b", lower):
            return "existing"
    return None


def _find_ten_digit_ids(message_log: List[Dict[str, Any]]) -> List[str]:
    found: List[str] = []
    for msg in message_log or []:
        if (msg.get("role") or "").lower() != "user":
            continue
        for match in re.finditer(r"\b(\d{10})\b", str(msg.get("content") or "")):
            found.append(match.group(1))
        # STT may drop a digit — also collect 9-digit runs for context
    return found


def _find_branch(message_log: List[Dict[str, Any]]) -> Optional[str]:
    for msg in reversed(message_log or []):
        lower = str(msg.get("content") or "").lower()
        for branch in VALID_BRANCHES:
            if branch in lower:
                return branch.title() if branch != "necklace road" else "Necklace Road"
    return None


def _find_doctor_or_department(message_log: List[Dict[str, Any]]) -> Optional[str]:
    dept_patterns = (
        r"\b(gynecolog\w+|obstetric\w+|pediatric\w+|cardiolog\w+|orthopedic\w+|dermatolog\w+)\b",
        r"\bdoctor\s+(\w+)\b",
        r"\bdr\.?\s+(\w+)\b",
        r"\bconsult\s+(?:a\s+)?(.+?)(?:\.|$)",
    )
    for msg in reversed(message_log or []):
        if (msg.get("role") or "").lower() != "user":
            continue
        text = str(msg.get("content") or "")
        lower = text.lower()
        if any(b in lower for b in VALID_BRANCHES) and not any(
            kw in lower for kw in ("doctor", "dr.", "dr ", "gynec", "obstetric", "department", "consult")
        ):
            continue
        for pattern in dept_patterns:
            match = re.search(pattern, lower, flags=re.IGNORECASE)
            if match:
                value = (match.group(1) if match.lastindex else match.group(0)).strip()
                if value and value not in ("an", "a", "the", "with"):
                    return value.title()
        if "department" in lower:
            return text.strip()
    return None


def extract_booking_state(message_log: List[Dict[str, Any]]) -> Dict[str, Optional[str]]:
    patient_type = _find_patient_type(message_log)
    ids = _find_ten_digit_ids(message_log)
    branch = _find_branch(message_log)
    doctor_or_dept = _find_doctor_or_department(message_log)

    mobile = None
    mr_number = None
    if ids:
        latest_id = ids[-1]
        if patient_type == "existing":
            mr_number = latest_id
        elif patient_type == "new":
            mobile = latest_id
        else:
            mobile = latest_id

    return {
        "patient_type": patient_type,
        "mobile": mobile,
        "mr_number": mr_number,
        "branch": branch,
        "doctor_or_department": doctor_or_dept,
    }


def _next_missing_field(state: Dict[str, Optional[str]]) -> Optional[str]:
    if not state.get("patient_type"):
        return "patient type (new or existing)"
    if state.get("patient_type") == "new" and not state.get("mobile"):
        return "10-digit mobile number"
    if state.get("patient_type") == "existing" and not state.get("mr_number"):
        return "MR Number"
    if not state.get("branch"):
        return "hospital branch (Bogulkunta, Miyapur, or Necklace Road)"
    if not state.get("doctor_or_department"):
        return "doctor name or department"
    return None


def format_booking_context(message_log: List[Dict[str, Any]]) -> str:
    state = extract_booking_state(message_log)
    if not any(state.values()):
        return ""

    lines = ["COLLECTED BOOKING INFORMATION (from this call — treat as authoritative):"]
    if state.get("patient_type"):
        label = "New" if state["patient_type"] == "new" else "Existing"
        lines.append(f"- Patient type: {label} patient")
    if state.get("mobile"):
        lines.append(f"- Mobile number: {state['mobile']}")
    if state.get("mr_number"):
        lines.append(f"- MR Number: {state['mr_number']}")
    if state.get("branch"):
        lines.append(f"- Branch: {state['branch']}")
    if state.get("doctor_or_department"):
        lines.append(f"- Doctor/Department: {state['doctor_or_department']}")

    missing = _next_missing_field(state)
    if missing:
        lines.append(f"NEXT REQUIRED FIELD: {missing}")
    else:
        lines.append("ALL MANDATORY FIELDS COLLECTED: proceed to final confirmation summary.")

    return "\n".join(lines)
