"""Experimental structural refinement and evidence-ID local review contracts."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re

import apply_assertion_scope_overlay as scope
from context_profile import mention_view
from run_recall_ladder import ACTIONS, RESTORABLE

LABELS=('present','absent','possible','conditional','hypothetical','historical')
REPAIRS=('none','layout_scope','clinical_retain','boundary_core','typed_alias','exam_attributes','mention_envelope','header_filter','clinical_semantics')
SKILL=Path(__file__).resolve().parents[1]/'skills/ehr-candidate-judge/SKILL.md'
CLINICAL={'disease_or_diagnosis','finding','procedure','medication_or_substance','family_history','symptom_or_sign'}
NUMBERED=re.compile(r'(?m)^\s*\d+[.)][ \t]+')
DIAG_HEADING=re.compile(r'(?im)^\s*(?:discharge diagnoses|diagnoses|diagnosis)\s*:')
POST=re.compile(r'\b(?:status\s+post|s/p|prior|previous|remote)\b',re.I)
DIRECT_CUE=re.compile(r'\b(?:no|without|denies|suspected|possible|presumed|rule out|if|unless)\b',re.I)
HEADER=re.compile(r'(?m)^\s*[A-Z][A-Z /_-]{2,45}:')

def occurrence(row,text):
    a,b=row.get('span_start'),row.get('span_end')
    if type(a) is not int or type(b) is not int or not 0<=a<b<=len(text):
        raise ValueError('Invalid source offsets')
    stored=row.get('span')
    if not isinstance(stored,str):
        raise ValueError('Missing stored surface')
    # The released extractor stores clean(source_value), not the raw substring.
    # Normalize whitespace only; do not accept different words or relocate spans.
    if ' '.join(text[a:b].split()) != ' '.join(stored.split()):
        raise ValueError('Source span mismatch at {}:{} for note {}'.format(
            a,b,row.get('note_row_id',row.get('note_id'))))
    return a,b

def core_offsets(text,a,b):
    """A separate surface view, never a replacement CUI or altered raw evidence."""
    phrase=text[a:b]
    prefix=re.match(r'(?i)(?:(?:intravenous|oral|subcutaneous|inhaled|topical|normal)\s+)+',phrase)
    if prefix and prefix.end()<len(phrase):
        a+=prefix.end()
    return a,b

def local_item(text,a,b):
    starts=[m.start() for m in NUMBERED.finditer(text)]
    before=max([s for s in starts if s<=a],default=0)
    after=min([s for s in starts if s>=b],default=len(text))
    # A list item never crosses the next uppercase section heading.
    heads=[m.start() for m in HEADER.finditer(text) if m.start()>=b]
    after=min([after]+heads)
    if before and after-before<=1600:
        return text[before:after],a-before,b-before,before
    return mention_view(text,a,b,events=False)

def structural_update(row,text,enabled=('layout_scope','boundary_core')):
    out=dict(row)
    a,b=occurrence(row,text)
    out['source_surface']=text[a:b]
    if 'boundary_core' in enabled:
        ca,cb=core_offsets(text,a,b)
        out.update(entity_core_start=ca,entity_core_end=cb,entity_core_text=text[ca:cb])
        if ca!=a:
            out['surface_modifiers']=text[a:ca]
    if 'layout_scope' in enabled and row.get('filter_action') in ACTIONS and row.get('concept_category_preview') in CLINICAL:
        item,x,y,origin=local_item(text,a,b)
        before=item[:x]
        headings=list(DIAG_HEADING.finditer(text[:a]))
        in_diagnoses=False
        if headings:
            between=text[headings[-1].end():a]
            in_diagnoses=not HEADER.search(between) and len(between)<2500
        label=None
        if in_diagnoses:
            if POST.search(before):
                label='historical'
            elif not DIRECT_CUE.search(before) and row.get('concept_category_preview') in {'disease_or_diagnosis','finding'}:
                label='present'
        # Preserve physical-exam list locality, including soft wraps in the same line item.
        if label is None and ('\n' in text[max(0,a-120):b+120] or NUMBERED.match(item)):
            scoped=dict(row,span_start=x,span_end=y,evidence=item,evidence_context=item)
            candidate,reason=scope.infer_assertion(scoped)
            if candidate in LABELS and reason not in {'no_local_nonpresent_cue_default_present','default_present'}:
                label=candidate
        if label is not None and label!=row.get('assertion_status_preview'):
            out['feedback_previous_assertion']=row.get('assertion_status_preview')
            out['assertion_status_preview']=label
            out['feedback_reason']='structure_local_item'
    if 'clinical_retain' in enabled and row.get('filter_action')=='context_only' and row.get('tracka_strict_reason') in RESTORABLE:
        view,x,y,_=local_item(text,a,b)
        before,after=view[:x],view[y:]
        explicit=(re.search(r'(?i)\b(?:no|denies|without|diagnosed with|treated for|has|with)\s*$',before) or
                  re.match(r'(?i)\s*(?:is present|is absent|was noted|: ?none)\b',after))
        if explicit and row.get('concept_category_preview') in CLINICAL and len(row['span'])>2:
            out.update(filter_action='review_candidate',needs_review=True,feedback_reason='explicit_clinical_retention')
    return out

def make_packet(window,rows,limit=8):
    eligible=[]
    for index,row in rows:
        a,b=row.get('span_start'),row.get('span_end')
        if type(a) is not int or type(b) is not int or not window['start']<=a<b<=window['end']:
            continue
        if row.get('filter_action') not in ACTIONS and not (row.get('filter_action')=='context_only' and row.get('tracka_strict_reason') in RESTORABLE):
            continue
        relative=a-window['start']
        risk=int(row.get('filter_action')=='context_only')*3+int(row.get('assertion_status_preview') not in {'present','not_applicable'})*2
        if re.search(r'\b(?:if|no|not|post|history|prn|as needed)\b',window['text'][max(0,relative-70):relative+80],re.I):risk+=1
        eligible.append((-risk,a,index,row))
    broad_items=[x for x in sorted(eligible) if x[3].get('filter_action') not in ACTIONS]
    current_items=[x for x in sorted(eligible) if x[3].get('filter_action') in ACTIONS]
    balanced=broad_items[:limit//2]+current_items[:limit-limit//2]
    indices={x[2] for x in balanced}
    balanced += [x for x in sorted(eligible) if x[2] not in indices]
    picked=[]
    seen=set()
    for _,a,index,row in balanced:
        key=(a,row['span_end'])
        if key in seen:continue
        seen.add(key)
        cid='C'+str(index)
        picked.append({'id':cid,'evidence_id':'E'+str(index),'span':row['span'],'start':a,'end':row['span_end'],
            'context':window['text'][max(0,a-window['start']-100):min(len(window['text']),row['span_end']-window['start']+100)],
            'category':row.get('concept_category_preview'),'current_action':row.get('filter_action'),
            'current_assertion':row.get('assertion_status_preview'),'filter_reason':row.get('tracka_strict_reason')})
        if len(picked)==limit:break
    return {'packet_id':window['window_id'],'note_id':window['note_id'],'text':window['text'],'candidates':picked}

def request(packet,model):
    properties={}
    for c in packet['candidates']:
        properties[c['id']]={'type':'object','additionalProperties':False,
          'properties':{'decision':{'enum':['keep','exclude','uncertain']},'assertion':{'enum':['unchanged',*LABELS]},
            'evidence_id':{'enum':[c['evidence_id']]},'repair':{'enum':list(REPAIRS)}},
          'required':['decision','assertion','evidence_id','repair']}
    schema={'type':'object','additionalProperties':False,'properties':properties,'required':list(properties)}
    return {'model':model,'temperature':0,'max_tokens':650,'stream':False,
       'response_format':{'type':'json_schema','json_schema':{'name':'candidate_review','strict':True,'schema':schema}},
       'messages':[{'role':'system','content':SKILL.read_text()},{'role':'user','content':json.dumps(packet,ensure_ascii=False)}]}

def validate(reply,packet):
    expected={c['id']:c for c in packet['candidates']}
    if not isinstance(reply,dict) or set(reply)!=set(expected):raise ValueError('Wrong or missing candidate IDs')
    for cid,decision in reply.items():
        if set(decision)!={'decision','assertion','evidence_id','repair'}:raise ValueError('Wrong schema')
        if decision['decision'] not in {'keep','exclude','uncertain'} or decision['assertion'] not in {'unchanged',*LABELS}:raise ValueError('Wrong decision')
        if decision['evidence_id']!=expected[cid]['evidence_id'] or decision['repair'] not in REPAIRS:raise ValueError('Wrong evidence or repair')
    return reply

def apply_review(rows,reply,packet):
    """Return a new experimental record stream, never mutate the input list."""
    valid=validate(reply,packet)
    from structured_candidate_refinement import semantic_guard
    result=[]
    for index,row in rows:
        out=dict(row)
        decision=valid.get('C'+str(index))
        guard=semantic_guard(row,decision) if decision else None
        if guard:
            out['local_review_blocked']=guard
            result.append((index,out));continue
        if decision and decision['decision']!='uncertain':
            out['local_review_previous']={k:row.get(k) for k in ('filter_action','assertion_status_preview')}
            out['local_review_packet']=packet['packet_id']
            if decision['decision']=='exclude':out['filter_action']='context_only'
            else:
                if row.get('filter_action') not in ACTIONS:out.update(filter_action='review_candidate',needs_review=True)
                if decision['assertion']!='unchanged' and row.get('filter_action')!='value_parse':out['assertion_status_preview']=decision['assertion']
        result.append((index,out))
    return result
