"""Opt-in, provenance-preserving candidate recovery. No benchmark label access."""
from collections import Counter
import re

from paired_refinement import ACTIONS, occurrence
from context_profile import mention_view
import apply_assertion_scope_overlay as scope

TYPES={'91187746':'medication_or_substance','67667581':'finding',
       '28321150':'procedure','47503797':'procedure','32816260':'device'}
TOKEN=re.compile(r'[A-Za-z][A-Za-z0-9]*(?:[-/][A-Za-z0-9]+)*')
ADMIN=re.compile(r'(?i)^(?:discharge status|condition at discharge|physical exam(?:ination)?|'
    r'discharge diagnoses|medications(?: on discharge)?|past medical history|family history)$')
FORM=re.compile(r'(?i)^(?:tablets?|capsules?|dose|doses|units?|mg|mcg|ml|mouth|oral|intravenous)$')
EXAM=re.compile(r'(?im)^\s*(?:physical exam(?:ination)?|examination|exam)\s*:')
MAJOR=re.compile(r'(?im)^\s*(?:pertinent results|hospital course|discharge diagnoses|'
    r'medications|assessment|plan|laboratory data|labs|imaging|history of present illness)\s*:')
MODIFIER=re.compile(r'(?i)\b(?:postoperative|post[- ]procedure|postprocedural|inframammary|'
    r'cervical|thoracic|lumbar|abdominal|pancreatic|pulmonary|renal|hepatic)\s+$')

def overlap(a,b,c,d):return a<d and b>c

def is_heading(row,text):
    a,b=occurrence(row,text)
    return bool(ADMIN.fullmatch(' '.join(row['span'].split())) and
                re.match(r'[ \t]*:',text[b:b+5]))

def semantic_guard(row,decision):
    """A reviewer cannot change ontology meaning by relabeling an anatomy anchor."""
    if decision['decision']!='keep':return None
    if FORM.fullmatch(row['span']):return 'standalone_form_or_route'
    if row.get('concept_category_preview')=='anatomy' and row.get('filter_action') not in ACTIONS:
        return 'anatomy_requires_composite_or_verified_remapping'
    return None

def in_exam(text,a):
    headings=list(EXAM.finditer(text[:a]))
    return bool(headings and not MAJOR.search(text[headings[-1].end():a]))

def structured_rows(rows,text,enabled):
    output=[]
    for index,row in rows:
        out=dict(row);a,b=occurrence(row,text)
        if 'header_filter' in enabled and is_heading(row,text):
            out.update(filter_action='context_only',feedback_reason='structural_section_heading')
        if 'exam_attributes' in enabled and row.get('filter_action')=='context_only' and in_exam(text,a):
            category=row.get('concept_category_preview')
            strict=row.get('tracka_strict_reason')
            reasons=set(row.get('reason_codes') or [])
            safe_reason=not strict or strict=='tracka_strict_clinical_attribute_aggressive'
            blocked=any('reject' in r or 'artifact' in r or 'route' in r for r in reasons)
            # Adjectival atoms modifying a following noun remain contextual.
            following=re.match(r'\s*([A-Za-z]+)',text[b:b+30])
            boundary=not following or bool(re.match(r'\s*[,.;:\n]',text[b:b+4])) or following.group(1).lower() in {'and','but','or','present','absent'}
            if category=='clinical_attribute' and safe_reason and not blocked and boundary and len(row['span'])>3:
                if not FORM.fullmatch(row['span']) and not re.fullmatch(r'(?i)initially|previous|post|normal|elevated|decreased|increased|placement',row['span']):
                    out.update(filter_action='review_candidate',needs_review=True,feedback_reason='exam_attribute_retention')
        if 'mention_envelope' in enabled and row.get('filter_action') in ACTIONS:
            start=a; anchors=[]
            if row.get('concept_category_preview') in {'disease_or_diagnosis','finding','procedure'}:
                prefix=MODIFIER.search(text[max(0,a-50):a])
                if prefix:start=max(0,a-50)+prefix.start()
                for _,other in rows:
                    if other.get('concept_category_preview')!='anatomy':continue
                    x,y=other['span_start'],other['span_end']
                    if 0<a-y<=3 and text[y:a].isspace():
                        start=min(start,x);anchors.append({'start':x,'end':y,'concept_id':other.get('concept_id')})
            if start<a:
                out.update(mention_start=start,mention_end=b,mention_text=text[start:b],
                    concept_id_scope='original_anchor_only',mention_modifier_anchors=anchors,
                    mention_modifier_text=text[start:a],mention_normalization_status='modifier_not_crosswalked')
        output.append((index,out))
    return output

def build_exact_candidates(cdb,texts):
    """Query all bounded source ngrams, not failed/gold spans. Preserve homonyms."""
    by_cui={}
    for type_id,category in TYPES.items():
        info=cdb.type_id2info.get(type_id)
        if info is not None:
            for cui in info.cuis:by_cui.setdefault(str(cui),set()).add(category)
    found={};stats=Counter();cache={}
    for nid,text in texts.items():
        tokens=list(TOKEN.finditer(text));matches=[]
        for i,first in enumerate(tokens):
            for last in tokens[i:i+5]:
                a,b=first.start(),last.end();surface=text[a:b]
                if b-a>90 or re.search(r'[^A-Za-z0-9\s/-]',surface):break
                if re.search(r'\n\s*\n',surface):break
                key='~'.join(surface.lower().split())
                if len(key)<4 or FORM.fullmatch(surface):continue
                if key not in cache:
                    info=cdb.name2info.get(key,{})
                    choices=[]
                    approved={str(cui) for cui,status in (info.get('per_cui_status') or {}).items() if status in {'P','A'}}
                    for cui,status in (info.get('per_cui_status') or {}).items():
                        cats=by_cui.get(str(cui),set())
                        if status not in {'P','A'} or len(cats)!=1:continue
                        ci=cdb.cui2info.get(cui,{})
                        choices.append((str(cui),next(iter(cats)),str(ci.get('preferred_name') or surface)))
                    # An ineligible-type homonym is still ambiguity, not a unique alias.
                    if len(approved)>1:
                        choices=[];stats['cross_type_ambiguous_aliases']+=1
                    cache[key]=sorted(set(choices))
                options=cache[key]
                if len(options)>1:stats['ambiguous_ngram_occurrences']+=1;continue
                if len(options)!=1:continue
                cui,category,preferred=options[0]
                matches.append({'span_start':a,'span_end':b,'span':surface,'concept_id':cui,
                    'concept_id_system':'SNOMED_CT','pretty_name':preferred,
                    'concept_category_preview':category,'linker_name':'typed_exact_cdb_supplement',
                    'linker_score':None,'mapping_evidence':'unique_approved_exact_alias',
                    'mapping_similarity_is_probability':False,'needs_review':True})
        found[nid]=matches;stats['unique_exact_alias_candidates']+=len(matches)
    stats['cached_ngram_queries']=len(cache)
    return found,dict(stats)

def add_exact_candidates(rows,text,nid,found,start_index):
    output=list(rows);occupied=[(r['span_start'],r['span_end']) for _,r in rows if r.get('filter_action') in ACTIONS]
    blocked=[(r['span_start'],r['span_end']) for _,r in rows if r.get('filter_action')=='reject_candidate']
    candidates=sorted(found,key=lambda r:(-(r['span_end']-r['span_start']),r['span_start'],r['concept_id']))
    for candidate in candidates:
        a,b=candidate['span_start'],candidate['span_end']
        if any(overlap(a,b,c,d) for c,d in occupied+blocked):continue
        view,x,y,origin=mention_view(text,a,b,events=True)
        # Exact names alone cannot justify a context-free standalone device.
        if candidate['concept_category_preview']=='device' and not re.search(r'(?i)\b(?:no|without|with|via|using|on|placed|inserted|removed|tube|catheter|nebulizer)\b',view):continue
        row=dict(candidate,note_row_id=nid,filter_action='review_candidate',assertion_status_preview='present',
                 evidence=view,evidence_context=view,span_start=x,span_end=y)
        assertion,_=scope.infer_assertion(row)
        row.update(span_start=a,span_end=b,assertion_status_preview=assertion,
            feedback_reason='typed_exact_alias_missing_anchor',source_surface=text[a:b])
        output.append((start_index,row));start_index+=1;occupied.append((a,b))
    return output,start_index
