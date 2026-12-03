"""Experimental recovery of supported pathology and observed measurements.

Does not invoke a model, replace a specific clinical concept with a generic one,
or erase source candidates on failed parses. Not enabled in the release CLI.
"""
import re

import add_medcat_measurement_overlay as measurement
from clinical_semantic_recovery import repair as semantic_repair, PATHOLOGY
from context_profile import mention_view
from paired_refinement import ACTIONS, occurrence
from mention_context import explicit_experiencer

HARD_FLAGS = {'empty_span', 'reject_exact_span', 'admin_section',
              'deid_date_range_artifact', 'education_brochure_artifact',
              'section_header_span', 'unit_or_route_span'}
DOSE = re.compile(r'(?i)\b(?:tablets?|capsules?|puffs?|dose|dosing|PO|IV|IM|BID|TID|QID|QHS|QAM|PRN|infusion|drip)\b')
TARGET = re.compile(r'(?i)\b(?:goal|target|maintain|keep|if|unless|when|would|should)\b')
LAB_UNIT = re.compile(r'(?i)\b(?:mmol/l|meq/l|mg/dl|g/dl|k/ul|u/l|iu/l)\b')


def local_measurement(text, start, end, alias, spec):
    """Parse the same local event, not a later medication section."""
    origin=max(0,start-160);stop=min(len(text),end+260)
    local,a,b,_=mention_view(text[origin:stop],start-origin,end-origin,events=True)
    if TARGET.search(local[:a]):
        return None
    if explicit_experiencer(local, a, b) == 'family':
        return None
    value=measurement.base.parse_lab_value(alias,spec['pretty_name'],local,a,b,
        note_text=local,note_start=a,note_end=b)
    if value.get('numeric_value') is None or value.get('measurement_context')!='observed_patient':
        return None
    # A dose is not an observed lab even if the broad parser returns a number.
    if DOSE.search(local) and not LAB_UNIT.search(str(value.get('value_text',''))):
        return None
    if measurement.base.is_medication_dose_not_lab_value(alias,spec['pretty_name'].lower(),'',local,value):
        return None
    return value,local


def measurement_rows(rows,text):
    """Only repair existing exact analyte anchors; no unbounded alias expansion."""
    out=[]
    for index,row in rows:
        candidate=dict(row);a,b=occurrence(row,text)
        alias=measurement.base.norm_key(row['span'])
        spec=measurement.spec_for_alias_key(alias)
        if (not spec or row.get('filter_action')=='reject_candidate'
            or set(row.get('filter_flags') or []) & HARD_FLAGS
            or row.get('concept_category_preview') not in {'lab_result_or_value','medication_or_substance','other','clinical_attribute'}
            or (row.get('filter_action')=='value_parse' and row.get('numeric_value') is not None)):
            out.append((index,candidate));continue
        parsed=local_measurement(text,a,b,alias,spec)
        if parsed is not None:
            value,context=parsed
            candidate.update(concept_id=spec['concept_id'],concept_id_system=spec['concept_id_system'],
                pretty_name=spec['pretty_name'],type_ids=list(spec['type_ids']),
                concept_category_preview='lab_result_or_value',filter_action='value_parse',
                assertion_status_preview='not_applicable',needs_review=True,
                measurement_repair='bounded_observed_value',measurement_previous={k:row.get(k) for k in
                    ('concept_id','concept_id_system','pretty_name','filter_action','numeric_value','value_status')},
                measurement_mapping_source='existing_TARGET_CONCEPTS_not_new_crosswalk',
                raw_linker_concept_id=row.get('raw_linker_concept_id',row.get('concept_id')),
                raw_linker_pretty_name=row.get('raw_linker_pretty_name',row.get('pretty_name')),
                evidence_context=context,value_context=context)
            for key in ('numeric_value','value_status','unit','comparator','value_text','value_parse_method','measurement_context'):
                candidate[key]=value.get(key)
        out.append((index,candidate))
    return out


def apply(rows,text,enabled):
    out=[(i,dict(r)) for i,r in rows]
    if 'clinical_semantics' in enabled:
        out=[(i,semantic_repair(r,text)) for i,r in out]
    if 'bounded_measurement' in enabled:
        out=measurement_rows(out,text)
    return out


def ontology_supplement_supported(row):
    """Fail closed on aliases whose names imply unsupported clinical specificity."""
    surface=' '.join(str(row.get('span','')).lower().split())
    name=' '.join(str(row.get('pretty_name','')).lower().split())
    if not PATHOLOGY.search(surface):return False
    if surface==name:return True
    if surface=='infection' and name in {'infectious disease','infection','communicable disease'}:return True
    tokens=lambda s:set(re.findall(r'[a-z]+',s))-{'of','the','a','an','disorder','finding'}
    return bool(tokens(surface)) and tokens(surface)==tokens(name)


def blocks_supplement(row):
    return (row.get('filter_action') in ACTIONS or row.get('filter_action')=='reject_candidate'
            or bool(set(row.get('filter_flags') or []) & HARD_FLAGS))
