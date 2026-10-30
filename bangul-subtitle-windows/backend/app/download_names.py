"""Portable download names from persisted job metadata; never rename stored data."""
import math
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath

KST = timezone(timedelta(hours=9))


def download_filename(job, extension, number=1):
    if extension not in ('txt', 'srt', 'vtt', 'smi', 'mp4', 'zip'):
        raise ValueError('Unsupported download extension')
    stem=PurePosixPath(job['name'].replace('\\','/')).stem
    stem=unicodedata.normalize('NFC',stem)
    stem=re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]','_',stem).strip(' .')[:90] or '영상'
    if re.match(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)',stem,re.I):stem='_'+stem
    model=job.get('model_repo') or job.get('model') or ''
    if model=='ghost613/faster-whisper-large-v3-turbo-korean':label='Turbo-Korean'
    else:
        alias=model.rsplit('/',1)[-1].removeprefix('faster-whisper-')
        label={'small':'Small','medium':'Medium','large-v3':'Large-v3',
               'turbo':'Turbo','large-v3-turbo':'Turbo'}.get(alias,'모델미상')
    seconds=job.get('interval_seconds')
    if isinstance(seconds,(int,float)) and not isinstance(seconds,bool) and math.isfinite(seconds) and 1<=seconds<=60:
        split=f'{seconds:g}초'
    else:
        split={'auto':'자동','adaptive':'가독성최적화-실험','sentence':'문장우선-이전'}.get(job.get('segmentation_mode') or 'auto','분할미상')
    created=job.get('batch_created')
    try:
        stamp=datetime.fromtimestamp(created,KST).strftime('%Y%m%d-%H%M%S')
    except (TypeError,ValueError,OverflowError,OSError):stamp='날짜미상'
    duplicate=f'_{number}' if number>1 else ''
    tail=f'_{label}_{split}_{stamp}.{extension}'
    budget=240-len((duplicate+tail).encode('utf-8'))
    stem=stem.encode('utf-8')[:max(budget,0)].decode('utf-8',errors='ignore') or '영상'
    return stem+duplicate+tail
