"""Deterministic valid responses for summary API/lifecycle regression tests."""
import json


def answer(prompt,schema):
    if 'selected' in schema['properties']:
        rows=json.JSONDecoder().raw_decode(prompt.split('자료:\n')[1])[0]
        selected={key:values[:schema['properties']['selected']['properties'][key]['maxItems']] for key,values in rows.items()}
        result=dict(selected=selected)
        if 'topics' in schema['properties']:
            result['topics']=schema['properties']['topics']['items']['enum'][:3]
        return result
    raise AssertionError('Unexpected summary output schema')
