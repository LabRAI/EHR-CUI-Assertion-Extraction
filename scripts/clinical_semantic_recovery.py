"""Optional semantic-category repair, without inventing or replacing concept IDs."""
import re
from paired_refinement import occurrence,ACTIONS
from context_profile import mention_view
import apply_assertion_scope_overlay as scope

PATHOLOGY=re.compile(r'(?i)\b(?:[a-z-]*(?:carcinoma|leukemia|leukaemia|lymphoma|sarcoma|melanoma|hematoma|haematoma)|'
    r'hemorrhage|haemorrhage|infection|infections|neoplasm|neoplasms|myeloma|retention)\b')
DISEASE_NAME=re.compile(r'(?i)\b(?:[a-z-]*(?:carcinoma|leukemia|leukaemia|lymphoma|sarcoma|melanoma|hematoma|haematoma)|'
    r'hemorrhage|haemorrhage|infection|infectious|disease|neoplasm|neoplasms|myeloma|retention|communicable)\b')
FREQUENCY=re.compile(r'(?i)^(?:bid|tid|qid|qod|qhs|qam|qpm|prn|po|iv|im|sc)$')
DOSING=re.compile(r'(?i)\b(?:sig|tablet|capsule|po|iv|mg|mcg|ml|times a day|daily|twice|dose|puff)\b')
PCP_CONTEXT=re.compile(r'(?i)\b(?:follow[ -]?up|appointment|primary care|provider|physician|doctor|contact|see|call)\b')
CARDIAC_CONTEXT=re.compile(r'(?i)\b(?:lima|svg|cabg|graft|coronary|stent|stenosis|stenoses|angiogram|angiography)\b')
BLOCK_FLAGS={'empty_span','reject_exact_span','admin_section','deid_date_range_artifact',
             'education_brochure_artifact','section_header_span','unit_or_route_span','generic_or_artifact_target'}

def repair(row,text):
    out=dict(row);a,b=occurrence(row,text)
    span=row['span'].strip();category=row.get('concept_category_preview');action=row.get('filter_action')
    local,x,y,_=mention_view(text,a,b,events=True)
    normalized=span.casefold()
    if row.get('linker_name')=='medcat_cdb_disease_ontology_exact_overlay' and category=='disease_or_diagnosis':
        reason=None
        if FREQUENCY.fullmatch(span) and DOSING.search(local):reason='abbreviation_dosing_not_disease'
        elif normalized=='pcp' and re.search(r'(?i)\b(?:with|your|his|her|their|contact|call|see)\s+(?:(?:your|the|his|her|their)\s+)?$',local[:x]) and not re.match(r'(?i)\s*(?:pneumonia|infection|prophylaxis)\b',local[y:]):reason='abbreviation_provider_not_disease'
        elif normalized=='lad' and CARDIAC_CONTEXT.search(local):reason='abbreviation_coronary_anatomy_not_disease'
        elif normalized=='mdi' and re.search(r'(?i)\b(?:puff|albuterol|inhalation|inhaler)\b',local):reason='abbreviation_inhaler_not_disease'
        if reason:
            out.update(filter_action='context_only',needs_review=True,semantic_repair_reason=reason)
            return out
    blocked=bool(set(row.get('filter_flags') or [])&BLOCK_FLAGS)
    if action=='context_only' and category in {'other','clinical_attribute'} and not blocked:
        name=str(row.get('pretty_name',''))
        if PATHOLOGY.search(span) and DISEASE_NAME.search(name) and not re.search(r'(?i)\b(?:control|prevention|department|education|screening|counseling)\b',name):
            # Keep the existing full morphology/finding ID and original surface.
            # Do not replace it with a generic disease ID merely to pass a filter.
            out.update(filter_action='review_candidate',needs_review=True,
                       concept_category_preview='disease_or_diagnosis',
                       semantic_repair_reason='clinical_pathology_was_context_type',
                       semantic_repair_previous_category=category,
                       semantic_id_unchanged=True)
            scoped=dict(out,evidence=local,evidence_context=local,span_start=x,span_end=y)
            label,reason=scope.infer_assertion(scoped)
            out.update(assertion_status_preview=label,semantic_assertion_reason=reason)
    return out
