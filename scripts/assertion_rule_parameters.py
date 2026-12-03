"""Explicit, default-equivalent controls consumed by assertion decision rules."""
from dataclasses import asdict, dataclass
from functools import lru_cache
import re


@dataclass(frozen=True)
class RuleParameters:
    conditional_left: int = 170
    conditional_right: int = 130
    hypothetical_left: int = 180
    hypothetical_right: int = 120
    possible_left: int = 160
    possible_right: int = 120
    antecedent_left: int = 130
    antecedent_right: int = 120
    historical_left: int = 170
    historical_right: int = 80
    refiner_left: int = 180
    refiner_right: int = 160
    frame_condition_left: int | None = None
    frame_condition_right: int | None = None
    frame_possible_left: int = 90
    frame_possible_right: int = 100
    frame_pending_right: int = 80
    frame_evaluation_left: int = 120
    frame_planned_left: int = 140
    frame_planned_right: int = 90
    frame_action_left: int = 90
    frame_action_plan_left: int = 110
    temporal_policy: str = 'legacy'
    ownership_policy: str = 'legacy'

    def checked(self):
        for name, value in asdict(self).items():
            if name in POLICY_VALUES:
                if type(value) is not str or value not in POLICY_VALUES[name]:
                    raise ValueError('Unknown assertion rule policy')
            elif name in CLAUSE_FIELDS and value is None:
                continue
            elif type(value) is not int or not 16 <= value <= 640:
                raise ValueError('Rule windows must be integer characters in [16, 640]')
        return self


POLICY_VALUES = {'temporal_policy': ('legacy', 'explicit_past_procedure'),
                 'ownership_policy': ('legacy', 'distinct_action')}
CLAUSE_FIELDS = {'frame_condition_left', 'frame_condition_right'}
DEFAULT = RuleParameters()
FIELDS = tuple(asdict(DEFAULT))


@lru_cache(maxsize=128)
def resolve(parameters=None):
    if parameters is None:
        return DEFAULT
    if not isinstance(parameters, RuleParameters):
        raise ValueError('Expected typed RuleParameters')
    return parameters.checked()


def contract():
    return {name: (dict(type='enum', allowed=list(POLICY_VALUES[name]),
                       default=value, meaning=('Explicit remote procedure only; no chronic-disease relabeling.'
                           if name == 'temporal_policy' else
                           'Exclude a trailing contingency attached to a structurally distinct action/object.'))
                   if name in POLICY_VALUES else
                   dict(type='integer_or_null', min=16, max=640, default=value, unit='characters',
                        meaning='Conditional event-frame boundary; null preserves the full clause, not the full note.')
                   if name in CLAUSE_FIELDS else
                   dict(type='integer', min=16, max=640, default=value, unit='characters',
                        meaning='Effective inner window in '+name.rsplit('_', 1)[0]+' consumer.'))
            for name, value in asdict(DEFAULT).items()}


def window_trace(text, start, end, parameters):
    policy = resolve(parameters)
    trace = {family: dict(requested_left=getattr(policy, family+'_left'),
                         requested_right=getattr(policy, family+'_right'),
                         start=max(0, start-getattr(policy, family+'_left')),
                         end=min(len(text), end+getattr(policy, family+'_right')))
            for family in ('conditional', 'hypothetical', 'possible', 'antecedent', 'historical', 'refiner')}
    clause_start = max(text.rfind(mark, 0, start) for mark in '.;\n') + 1
    stops = [text.find(mark, end) for mark in '.;\n']
    clause_end = min([x for x in stops if x >= 0], default=len(text))
    for name in FIELDS:
        if not name.startswith('frame_'):
            continue
        value = getattr(policy, name)
        left = name.endswith('_left')
        a = clause_start if not left or value is None else max(clause_start, start-value)
        b = clause_end if left or value is None else min(clause_end, end+value)
        trace[name] = dict(requested=value, start=a, end=b,
                           boundary='clause', interpretation='available envelope; semantic checks still apply')
    return trace


REMOTE = re.compile(r'\b(?:prior|previous|remote|years? ago|months? ago|at that time)\b', re.I)
PAST_EVENT = re.compile(r'\b(?:(?:was|were|had been)\s+(?:admitted|hospitali[sz]ed)|underwent|required)\b', re.I)
FUTURE = re.compile(r'\b(?:if|unless|will|would|may|might|consider|plan(?:ned|ning)?|should|could)\b', re.I)
CURRENT = re.compile(r'\b(?:now|currently|today|ongoing|continues?)\b', re.I)
NEGATIVE = re.compile(r'\b(?:no|not|without|denies|denied|never)\b', re.I)
FAMILY = re.compile(r'\b(?:mother|father|brother|sister|family history)\b', re.I)

ACTION_BOUNDARY = re.compile(r'\b(?:so|therefore|whereas|however)\b|;\s*(?:instead|then)\b', re.I)
TRAILING_CONTINGENCY = re.compile(r'\b(?:as needed|prn|if|unless)\b', re.I)
OTHER_ACTION = re.compile(r'\b(?:take|use|start|begin|give|administer|add|consider|obtain|order)\s+', re.I)
ANAPHORIC_OBJECT = re.compile(r'^(?:(?:this|that|the same)\s+)?(?:it|them|this|that|these|those|same|treatment|therapy)\b', re.I)


def distinct_action_boundary(text, start, end, target, parameters):
    """Return verified scope evidence, not a label or LLM-supplied text edit."""
    policy = resolve(parameters)
    if policy.ownership_policy != 'distinct_action':
        return None
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
        return None
    if re.search(r"\b(?:do not|don't|should not|never|avoid)\s+(?:(?:take|use|give|administer)\s+)?[^.;!?]{0,60}$",
                 text[max(0,start-120):start],re.I):
        return None
    after = text[end:min(len(text), end+640)]
    target_key = ' '.join(target.lower().split())
    for boundary in ACTION_BOUNDARY.finditer(after):
        tail = after[boundary.end():]
        cue = TRAILING_CONTINGENCY.search(tail)
        if not cue:
            continue
        actions = list(OTHER_ACTION.finditer(tail[:cue.start()]))
        if not actions:
            continue
        action = actions[-1]
        object_text = tail[action.end():cue.start()].strip(' ,:')
        object_key = re.sub(r'^(?:a|an|the)\s+', '', ' '.join(object_text.lower().split()))
        if (not re.search(r'[a-z]{2}', object_key) or ANAPHORIC_OBJECT.search(object_key)
                or not target_key or re.search(r'\b'+re.escape(target_key)+r'\b', object_key)
                or re.search(r'[.;!?]', object_text)):
            continue
        return dict(boundary=end+boundary.start(),
                    boundary_text=boundary.group(),
                    action_start=end+boundary.end()+action.start(),
                    cue_start=end+boundary.end()+cue.start(),
                    object_text=object_text, reason='distinct_action_owns_trailing_contingency')
    return None


def explicit_past_procedure(text, start, end, category, parameters):
    """A narrow remote-event capability, not a universal Historical override."""
    policy = resolve(parameters)
    if policy.temporal_policy != 'explicit_past_procedure' or category != 'procedure':
        return None
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
        return None
    before = text[max(0, start-policy.historical_left):start]
    after = text[end:min(len(text), end+policy.historical_right)]
    remote = REMOTE.search(before)
    past = list(PAST_EVENT.finditer(before))
    if not remote or not past:
        return None
    last = past[-1]
    if (FUTURE.search(before+after) or CURRENT.search(before+after)
            or FAMILY.search(before) or NEGATIVE.search(before[last.end():]+after)
            or re.search(r'[.;!?]', before[last.end():])
            or not re.search(r'\b(?:requiring|required|underwent|received|had)\b', before[last.start():], re.I)):
        return None
    return 'historical', 'configured_explicit_remote_procedure_event'
