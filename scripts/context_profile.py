"""Experimental mention-anchored profiles; production defaults are unchanged."""
from dataclasses import asdict, dataclass
import re

import apply_assertion_scope_overlay as scope
import refine_tracka_candidates as refine
from mention_context import mention_view as shared_mention_view


@dataclass(frozen=True)
class Profile:
    name: str
    layout: bool = False
    events: bool = False
    experiencer: bool = False
    restore: bool = False
    guarded: bool = False


PROFILES = {
    "fixed": Profile("fixed"),
    "mention_scope": Profile("mention_scope", layout=True),
    "event_scope": Profile("event_scope", layout=True, events=True, experiencer=True),
    "event_scope_recall": Profile("event_scope_recall", layout=True, events=True, experiencer=True, restore=True),
    "event_guarded": Profile("event_guarded", layout=True, events=True, guarded=True),
}
TARGETS = {"keep_candidate", "review_candidate", "value_parse"}
CLINICAL = {"disease_or_diagnosis", "finding", "procedure", "medication_or_substance", "family_history", "symptom_or_sign"}
FAMILY = re.compile(r"\b(?:mother|father|sister|brother|daughter|son|maternal|paternal|family history)\b", re.I)
PATIENT = re.compile(r"\b(?:the patient|patient|pt|he|she)\b", re.I)
ACTION_BREAK = re.compile(r"\b(?:but|whereas|while)\b|\band\s+(?=(?:consider|plan|start|continue|maintain|discuss|counsel|will|may)\b)", re.I)
SHARED_MODALITY = re.compile(r"\b(?:if|unless|when|provided|plan|planned|planning|consider|may|might|will|would|could)\b", re.I)
INDEPENDENT_CONTRAST = re.compile(r"\s*(?:no\b|denies\b|without\b|continue\b|consider\b|plan\b|start\b|stop\b|hold\b|resume\b|initiate\b|there\s+(?:is|are)\b)", re.I)
HEADER = re.compile(r"^\s*(?:[-*]\s+|\d+[.)]\s+|[A-Za-z][A-Za-z /-]{1,35}:)")
SECTION = re.compile(r"^\s*(?:assessment|plan|history|medications|allergies|family history|social history|physical examination)\s*:?[ \t]*$", re.I)


def mention_view(text, start, end, *, events=False):
    return shared_mention_view(text, start, end, events=events)


def predict(row, text, profile):
    """Apply an allowlisted profile to a copy; never invent concept identifiers."""
    if isinstance(profile, str):
        profile = PROFILES[profile]
    out = dict(row)
    if profile.name == "fixed":
        return out
    start, end = row.get("span_start"), row.get("span_end")
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
        out["loop_abstention"] = "missing_exact_note_alignment"
        return out
    span = text[start:end]
    if re.sub(r"\s+", " ", span).lower().strip() != re.sub(r"\s+", " ", str(row.get("span", ""))).lower().strip():
        out["loop_abstention"] = "span_text_mismatch"
        return out
    view, a, b, left = mention_view(text, start, end, events=profile.events)
    if profile.guarded:
        unsplit, _, _, unsplit_left = mention_view(text, start, end, events=False)
        if left == unsplit_left and view == unsplit:
            out["loop_profile"] = profile.name
            out["loop_scope_reason"] = "no_proven_event_boundary_keep_current"
            return out
    category = row.get("concept_category_preview", "")
    if row.get("filter_action") in TARGETS and category in CLINICAL:
        scoped = dict(row, span=span, span_start=a, span_end=b, evidence=view, evidence_context=view)
        label, reason = scope.infer_assertion(scoped)
        scoped["assertion_status_preview"] = label
        refine.refine_assertion(scoped, view)
        out["loop_previous_assertion"] = row.get("assertion_status_preview")
        out["assertion_status_preview"] = scoped.get("assertion_status_preview")
        out["loop_scope_reason"] = scoped.get("tracka_assertion_reason", reason)
    if profile.experiencer and category in CLINICAL:
        before, after = view[:a], view[b:]
        subjects = [(m.start(), "family") for m in FAMILY.finditer(before)]
        subjects += [(m.start(), "patient") for m in PATIENT.finditer(before)]
        trailing_family = re.match(r"\s*:\s*(?:mother|father|sister|brother|daughter|son)\b", after, re.I)
        if trailing_family or subjects:
            who = "family" if trailing_family else max(subjects)[1]
            out["loop_previous_experiencer"] = row.get("experiencer_preview")
            out["experiencer_preview"] = who
            if who == "family" and category in {"disease_or_diagnosis", "finding"}:
                out["loop_previous_category"] = row.get("concept_category_preview")
                out["concept_category_preview"] = "family_history"
    if profile.restore and row.get("filter_action") == "context_only":
        reason = row.get("tracka_strict_reason")
        evidence = bool(re.search(r"\b(?:diagnosed|treated|receiving|taking|started|positive|negative|normal|abnormal)\b", view, re.I))
        if (row.get("tracka_strict_previous_action") in TARGETS and
                reason in {"tracka_strict_clinical_attribute_aggressive", "tracka_strict_lab_without_value"} and evidence):
            out.update(filter_action="review_candidate", needs_review=True, loop_restored=True)
    out["loop_profile"] = profile.name
    out["loop_scope_start"], out["loop_scope_end"] = left, left+len(view)
    return out


def profile_contract():
    return {name: asdict(value) for name, value in PROFILES.items()}
