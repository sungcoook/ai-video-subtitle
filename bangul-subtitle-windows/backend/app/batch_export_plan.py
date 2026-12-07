"""
batch_export_plan.py - 일괄 내려받기 "확인 계획"을 만드는 순수 함수. DB 조회는 BatchDownloads 가 한다.

전체 흐름에서의 위치:
  화면 일괄 다운로드 창 → GET 계획(BatchDownloads.plan) → build_plan() 결과를 화면에 보여 준다
  (포함·제외 영상과 사유, ZIP 이름). 사용자가 확인하면 계획의 plan_key 를 들고 시작을 요청하고,
  BatchDownloads.start 와 _snapshot 이 계획을 다시 만들어 plan_key 가 같을 때만 ZIP 을 만든다.

plan_key:
  [묶음 ID, 형식, 인코딩, 작업 행 전체]의 SHA256. 확인 뒤 작업 상태·저장본(revision)이 바뀌면
  키가 달라져 "변경되었습니다" 409 로 막는다.
  json.dumps 의 **기본 구분자**(', ', ': ')를 일부러 쓴다. 이 해시는 tests/fixtures/
  batch_plan_baseline.json 에 고정되어 있어, json_text.canonical_json(압축 구분자)으로 바꾸면
  같은 대상의 키가 달라진다.

의존: download_names.folder_archive_name(나머지 이름 짓기 함수는 인자로 받는다: archive_names, download_filename)
  이 모듈을 쓰는 곳: batch_download(BatchDownloads._plan). 테스트: tests/test_whitebox_batch_upload.py,
      tests/test_file_contracts.py(batch_plan_baseline.json 고정값 비교)
왜 따로 있나: DB·파일을 건드리지 않는 계산만 모아, 같은 입력에 같은 plan_key 가 나오는지 따로 시험할 수 있게 한다.
"""
# 표준 라이브러리: plan_key 해시(SHA256)와 해시 입력 직렬화(json.dumps)
import hashlib
import json

# 폴더 업로드 묶음이면 공통 폴더 이름으로 ZIP 이름을 짓는다(아니면 None)
from .download_names import folder_archive_name


def build_plan(batch_id, fmt, encoding, jobs, available, excluded, *, archive_namer, filename):
    """일괄 내려받기 확인 계획 dict 를 만든다.

    호출: batch_download.BatchDownloads._plan(계획 조회·시작 직전 재확인·ZIP 고정 직전 재확인)
    입력: batch_id - 묶음 ID, fmt - 형식(txt·srt·vtt·smi·mp4·analysis), encoding - 'utf-8'·'cp949',
          jobs - 묶음의 모든 작업 행(dict), available - 내려받을 작업, excluded - 제외 작업과 사유,
          archive_namer(jobs, 확장자) - ZIP 안 이름 목록, filename(job, 'zip') - ZIP 파일 이름
    출력: {'batch_id', 'format', 'encoding', 'plan_key', 'archive_filename', 'total'(전체 영상 수),
           'available'(담을 영상 수), 'excluded_count', 'files', 'excluded'}
          화면 확인 창과 BatchDownloads 작업(task)의 바탕이 된다.
    주의: fmt == 'analysis'(목차)는 영상마다 ZIP 폴더를 만들므로 항목 이름 확장자를 'zip' 으로 짓는다.
    """
    # 해시 입력에 제외 영상까지 포함된 jobs 전체가 들어간다. 제외 영상이 완료되기만 해도 키가 바뀐다.
    key = hashlib.sha256(json.dumps([batch_id, fmt, encoding, jobs],
                                    ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    names = archive_namer(available, 'zip' if fmt == 'analysis' else fmt)
    files = []
    for job, name in zip(available, names):
        file = {'id': job['id'], 'name': job['name'], 'relative_path': job['relative_path'],
                'revision': job['revision'], 'filename': name}
        if fmt == 'analysis':
            file['analysis_id'] = job['analysis_id']
            file['analysis_revision'] = job['analysis_revision']
        files.append(file)
    # 폴더로 올린 묶음은 폴더 이름을 쓴다. 아니면 첫 번째 대상 영상(없으면 첫 작업)의 모델·분할·시각을 빌려 짓는다.
    if available:
        archive_source = available[0]
    elif jobs:
        archive_source = jobs[0]
    else:
        archive_source = {}
    # 이름 규칙의 원본 파일명 자리만 '일괄결과-<형식>.zip' 으로 바꿔 download_filename 에 넘긴다.
    archive_job = {**archive_source, 'name': f'일괄결과-{fmt.upper()}.zip'}
    return {'batch_id': batch_id, 'format': fmt, 'encoding': encoding, 'plan_key': key,
            'archive_filename': folder_archive_name(jobs) or filename(archive_job, 'zip'),
            'total': len(jobs), 'available': len(files), 'excluded_count': len(excluded),
            'files': files, 'excluded': excluded}
