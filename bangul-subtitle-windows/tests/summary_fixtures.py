"""Deterministic valid responses for summary API/lifecycle regression tests."""
import json


def answer(prompt,schema):
    if 'summary' in schema['properties'] or 'note' in schema['properties']:
        from backend.app.sentence_segmentation import kiwi_analyzer
        marker='목차별 내부 요약:\n' if 'summary' in schema['properties'] else '자료:\n'
        rows=json.JSONDecoder().raw_decode(prompt.split(marker)[1])[0]
        texts=list(dict.fromkeys(s.text.rstrip('. ') + '.' for row in rows for s in kiwi_analyzer().split_into_sents(row['text'], return_tokens=True)))
        if 'note' in schema['properties']:return dict(note=' '.join(texts[:4]))
        # Test doubles verify transport/lifecycle, never generated quality.
        if len(texts)<3:texts.insert(0,'이 강의는 '+rows[0]['title']+'의 내용을 다룹니다.')
        if len(texts)<3:texts.append('자료의 내용을 확인합니다.')
        if len(texts)>10:
            size=(len(texts)+9)//10
            texts=[' '.join(t.rstrip('. ')+('이고' if i<len(texts[start:start+size])-1 else '.')
                    for i,t in enumerate(texts[start:start+size])) for start in range(0,len(texts),size)]
        return dict(summary=' '.join(texts))
    if 'selected' in schema['properties']:
        rows=json.JSONDecoder().raw_decode(prompt.split('자료:\n')[1])[0]
        selected={key:values[:schema['properties']['selected']['properties'][key]['maxItems']] for key,values in rows.items()}
        result=dict(selected=selected)
        if 'topics' in schema['properties']:
            result['topics']=schema['properties']['topics']['items']['enum'][:3]
        return result
    raise AssertionError('Unexpected summary output schema')
