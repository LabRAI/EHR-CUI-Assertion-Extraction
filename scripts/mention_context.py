"""Shared, source-aligned context for opt-in assertion adjudication."""
from functools import lru_cache
from bisect import bisect_left, bisect_right
import re

POLICIES = ("legacy", "mention_v1")
ACTION_BREAK = re.compile(r"\b(?:but|whereas|while)\b|\band\s+(?=(?:consider|plan|start|continue|maintain|discuss|counsel|will|may)\b)", re.I)
SHARED_MODALITY = re.compile(r"\b(?:if|unless|when|provided|plan|planned|planning|consider|may|might|will|would|could)\b", re.I)
INDEPENDENT_CONTRAST = re.compile(r"\s*(?:no\b|denies\b|without\b|continue\b|consider\b|plan\b|start\b|stop\b|hold\b|resume\b|initiate\b|there\s+(?:is|are)\b)", re.I)
HEADER = re.compile(r"^\s*(?:[-*]\s+|\d+[.)]\s+|[A-Za-z][A-Za-z /-]{1,35}:)")
SECTION = re.compile(r"^\s*(?:assessment|plan|history|medications|allergies|family history|social history|physical examination)\s*:?[ \t]*$", re.I)
FAMILY = re.compile(r"\b(?:mother|father|sister|brother|daughter|son|maternal|paternal|family history)\b", re.I)
PATIENT = re.compile(r"\b(?:the patient|patient|pt|he|she)\b", re.I)


@lru_cache(maxsize=16)
def _layout(text):
    # Cache only a bounded number of source notes, never a context-dependent label.
    chars = list(text)
    separators = []
    for match in re.finditer(r"[.;!?]|\r?\n", text):
        left, right = match.span()
        token = match.group()
        if token == "." and left and right < len(text) and text[left-1].isdigit() and text[right].isdigit():
            continue
        if "\n" in token:
            previous = text[text.rfind("\n", 0, left)+1:left]
            next_end = text.find("\n", right)
            following = text[right:next_end if next_end >= 0 else len(text)]
            hard = (not previous.strip() or not following.strip() or HEADER.match(following)
                    or SECTION.match(previous) or SECTION.match(following)
                    or previous.rstrip().endswith((".", ";", "!", "?")))
            soft = not hard and (following[:1].isspace() or following[:1].islower()
                    or re.search(r"\b(?:no|without|denies|possible|suspected|of|for|and|or)\s*:?$", previous, re.I))
            if soft:
                chars[left:right] = " " * (right-left)
                continue
        separators.append((left, right))
    return "".join(chars), tuple(separators)


@lru_cache(maxsize=32)
def _indexed_layout(text, events):
    view, separators = _layout(text)
    intervals = list(separators)
    if events:
        sentence_boundaries = sorted({0, len(text), *(point for pair in separators for point in pair)})
        for match in ACTION_BREAK.finditer(text):
            clause_start = sentence_boundaries[bisect_right(sentence_boundaries, match.start())-1]
            before = text[clause_start:match.start()]
            if match.group().lower().startswith("and"):
                if SHARED_MODALITY.search(before):
                    continue
            elif not INDEPENDENT_CONTRAST.match(text[match.end():]):
                continue
            intervals.append(match.span())
    intervals.sort()
    merged = []
    for left, right in intervals:
        if merged and left <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(right, merged[-1][1]))
        else:
            merged.append((left, right))
    return view, tuple(left for left, _ in merged), tuple(right for _, right in merged)


def mention_view(text, start, end, *, events=False):
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
        raise ValueError("Invalid mention offsets")
    view, starts, ends = _indexed_layout(text, events)
    previous = bisect_right(ends, start)-1
    following = bisect_left(starts, end)
    left = ends[previous] if previous >= 0 else 0
    right = starts[following] if following < len(starts) else len(text)
    return view[left:right], start-left, end-left, left


@lru_cache(maxsize=8192)
def _target_pattern(target):
    return re.compile(r"(?<!\w)" + r"\s+".join(re.escape(x) for x in target.split()) + r"(?!\w)", re.I)


def bind_mention(row, text):
    start, end = row.get("span_start"), row.get("span_end")
    if not isinstance(text, str):
        raise ValueError("Missing original source note")
    if type(start) is not int or type(end) is not int:
        raise ValueError("Invalid mention offsets")
    return _aligned_context(text, start, end, str(row.get("span") or ""))


@lru_cache(maxsize=128)
def _aligned_context(text, start, end, target):
    view, a, b, left = mention_view(text, start, end, events=True)
    if not target or " ".join(text[start:end].split()).casefold() != " ".join(target.split()).casefold():
        raise ValueError("Mention text does not match source offsets")
    occurrences = list(_target_pattern(target).finditer(view))
    if len(occurrences) != 1 or occurrences[0].span() != (a, b):
        raise ValueError("Repeated or unaligned mention in shared context")
    return view, a, b, left


def explicit_experiencer(view, start, end):
    before, after = view[:start], view[end:]
    if re.match(r"\s*:\s*(?:mother|father|sister|brother|daughter|son)\b", after, re.I):
        return "family"
    subjects = [(m.start(), "family") for m in FAMILY.finditer(before)]
    subjects += [(m.start(), "patient") for m in PATIENT.finditer(before)]
    return max(subjects)[1] if subjects else None


def clear_context_cache():
    _layout.cache_clear()
    _indexed_layout.cache_clear()
    _target_pattern.cache_clear()
    _aligned_context.cache_clear()
