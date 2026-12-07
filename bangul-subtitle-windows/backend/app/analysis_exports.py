"""
analysis_exports.py - 영상 하나의 목차 결과를 내려받을 파일(TXT·JSON·VTT·km101 JSON·CSV·ZIP) 바이트로 만든다.

전체 흐름에서의 위치:
  검토 화면 "목차 다운로드" → GET /api/videos/{id}/analysis/download (analysis_routes)
  일괄 다운로드 ZIP의 analysis 형식 → batch_download._write_analysis_entry
  둘 다 export_files() 의 결과를 그대로 쓴다. DB·파일을 바꾸지 않는 순수 함수만 있다.
  화면 결과 표(result-table.js)와 CSV 는 result_table() 하나로 만들어 내용이 어긋나지 않는다.
  clock() 은 문제 생성(question_generation)도 AIHub 문항의 근거 시각(HH:MM:SS.mmm)을 만들 때 쓴다.

입력 두 가지(ENGINEERING 7.1 내보내기):
  result - analysis_runs.result 의 저장 형식 결과(schema v5). TXT·native JSON·VTT 의 재료다
  compat - analysis_compat.saved_km101 이 만든 km101 사전. km101 JSON·CSV·화면 표의 재료다

핵심 원칙:
  - 결과 단위는 영상 한 개다. 일괄 ZIP 도 영상마다 이 함수들을 따로 부르고, 여러 영상을 합친 표·파일은 만들지 않는다.
  - 파일 이름은 safe_stem(영상 이름) + 형식별 끝(.목차.txt·.analysis.json·.chapters.vtt·.json·.csv)이다.
    analysis_routes.DOWNLOAD_FORMATS 가 같은 끝으로 파일을 찾으므로 둘을 함께 고쳐야 한다.
  - CSV 는 Excel 에서 여는 파일이라 수식 주입을 막는다(FORMULA_START).

주요 공개 함수:
  export_files(result, compat) - {파일명: 바이트}      single_zip - 그 파일들을 ZIP 하나로
  result_table(compat)         - 화면 표·CSV 공통 행    table_csv  - 표 → CSV 바이트
  file_manifest                - 일괄 ZIP manifest.json 의 영상별 항목
  safe_stem / clock            - 파일명 줄기 / ms → 'HH:MM:SS.mmm'

의존: 표준 라이브러리만(csv·hashlib·io·json·re·zipfile).
  이 파일을 쓰는 모듈: analysis_routes(download: export_files·result_table·safe_stem·single_zip),
    batch_download(_write_analysis_entry: export_files·safe_stem·file_manifest, 지연 import), question_generation(clock)
"""
# 표준 라이브러리만 쓴다(외부 의존 없음).
import csv        # 결과 표 → CSV(칸 안의 쉼표·따옴표·줄바꿈 이스케이프)
import hashlib    # manifest.json 의 파일별 SHA256
import io         # 파일을 디스크에 쓰지 않고 메모리에서 CSV·ZIP 바이트를 만든다
import json       # native JSON·km101 JSON 직렬화
import re         # 다운로드 파일명에서 Windows 금지 문자·예약 이름 거르기
import zipfile    # 단일 목차 ZIP(.목차.zip)

TABLE_COLUMNS = ('번호', '시작', '끝', '제목', '소제목', '요약', '태그')   # 화면 표·CSV 공통 열
TABLE_SEPARATOR = ' | '                     # 한 칸에 여러 값(소제목·태그)을 잇는 글자. 값 수가 달라 열로 나누지 않는다
FORMULA_START = ('=', '+', '-', '@', '\t', '\r')   # Excel 이 수식으로 실행할 수 있는 첫 글자


def clock(ms):
    """정수 ms → WebVTT 시각 'HH:MM:SS.mmm'.

    예: 3723004 → '01:02:03.004'. 반올림 없이 ms 를 그대로 쓴다(km101 의 초 단위 시각은 analysis_compat.km101_clock).
    쓰임: 목차 TXT 의 시작 시각, 목차 VTT 의 큐 시각, question_generation 의 audio_start_time·audio_end_time.
    """
    seconds, milli = divmod(ms, 1000)
    minutes, second = divmod(seconds, 60)
    hours, minute = divmod(minutes, 60)
    return f'{hours:02}:{minute:02}:{second:02}.{milli:03}'


def safe_stem(name):
    """영상 파일명에서 확장자를 떼고 Windows 에서 쓸 수 없는 문자를 바꾼 다운로드 파일명 줄기.

    처리 순서: 마지막 '.' 뒤를 뗀다 → \\ / : * ? " < > | 와 제어 문자(0x00~0x1f)를 '_' 로 바꾼다
               → 앞뒤 공백·점을 뗀다 → 70자로 자른다(경험적 값).
    남은 것이 없거나 Windows 예약 이름(con·prn·aux·nul·com1~9·lpt1~9, 대소문자 무시)이면 '영상' 을 쓴다.
    예: 'a:b?.mp4' → 'a_b_', 'con.mp4' → '영상', '.hidden' → '영상'.
    호출: export_files, analysis_routes.download(응답 파일 이름), batch_download(ZIP 안 폴더 이름).
    주의: 확장자가 없는데 이름 안에 점이 있으면 마지막 점 뒤가 잘린다. 영상 이름에는 확장자가 있다고 본다.
    """
    stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', name.rsplit('.', 1)[0]).strip(' .')[:70]
    if not stem or re.fullmatch(r'(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])', stem):
        stem = '영상'
    return stem


def result_table(compat):
    """km101 JSON → 표 {'columns', 'rows'}. 첫 행은 영상 전체, 다음 행부터 목차 하나씩이다.

    빼는 항목: 다른 항목과 값이 같은 contents_text·tag_text·summary, 항상 빈 ko2en_*·error_message, 내부 ID input_key,
    대본 4종(Excel 한 칸 한도 32,767자를 넘고, 자막 줄이 목차 경계에 맞지 않는다. 대본은 TXT·SRT 로 받는다. 사용자 결정).

    호출: analysis_routes.download(format=table → 화면 결과 표 result-table.js 가 그대로 그린다),
          export_files(CSV 파일의 재료, table_csv 로 넘긴다).
    입력: compat - analysis_compat.saved_km101 이 만든 km101 사전(local 은 영상 하나).
    출력: {'columns': TABLE_COLUMNS 목록, 'rows': [[칸 문자열 7개], …]}. 시각은 km101 의 'HH:MM:SS' 그대로다.
    주의: 첫 행의 시작·끝은 첫 목차의 시작·마지막 목차의 끝이다. 목차가 하나 이상이라는 전제다
          (validate_new_chapters 가 빈 목차 목록을 거부하므로 저장된 결과에는 항상 있다).
    """
    local = compat['local'][0]
    timeline = local['timeline_text']
    rows = [['전체', timeline[0]['timeline_start'], timeline[-1]['timeline_end'], local['input_name'], '',
             compat['summary_all_text'], TABLE_SEPARATOR.join(compat['tag_all_text'])]]
    for number, chapter in enumerate(timeline, 1):
        rows.append([str(number), chapter['timeline_start'], chapter['timeline_end'], chapter['timeline_title'],
                     TABLE_SEPARATOR.join(chapter['timeline_subtitle']), chapter['timeline_summary'], ''])
    return {'columns': list(TABLE_COLUMNS), 'rows': rows}


def table_csv(table):
    """표 → Excel 에서 바로 열리는 CSV 바이트(UTF-8 BOM, CRLF). 수식으로 실행될 수 있는 칸은 앞에 ' 를 붙인다.

    호출: export_files(compat 이 있을 때 <이름>.csv).
    입력: table - result_table 의 {'columns', 'rows'}(칸은 모두 문자열이어야 한다. startswith 를 부른다).
    왜 BOM: BOM 이 없으면 Excel 이 시스템 코드 페이지로 읽어 한글이 깨진다.
    주의: ' 접두는 CSV 에만 붙인다. 화면 표(result_table 결과를 그대로 보냄)에는 붙지 않는다. 열 이름에는 붙이지 않는다.
    """
    output = io.StringIO(newline='')
    writer = csv.writer(output, lineterminator='\r\n')
    writer.writerow(table['columns'])
    for row in table['rows']:
        writer.writerow(["'" + cell if cell.startswith(FORMULA_START) else cell for cell in row])
    return output.getvalue().encode('utf-8-sig')


def export_files(result, compat=None):
    """목차 결과 → {파일명: 바이트}.

    입력: result - analysis_runs.result (schema v5), compat - km101 JSON(없으면 생략)
    출력 파일:
      <이름>.목차.txt      : 사람이 읽는 목차 (UTF-8 BOM, CRLF — 메모장에서 바로 열리도록)
      <이름>.analysis.json : 결과 원본 JSON
      <이름>.chapters.vtt  : 플레이어에서 쓰는 목차 트랙(WebVTT)
      <이름>.json          : km101 JSON. compat 이 있을 때만 (UTF-8 BOM, 들여쓰기 4 — reference 결과 파일 rs101.json 과 같은 이름·형식)
      <이름>.csv           : 결과 표(result_table). compat 이 있을 때만
    호출: analysis_routes.download(형식 하나를 골라 그 파일만 보낸다), single_zip, batch_download._write_analysis_entry.
    주의: 파일명 끝은 analysis_routes.DOWNLOAD_FORMATS 와 같아야 한다(라우트가 이름 전체로 이 사전에서 꺼낸다).
          native JSON·VTT 는 BOM 없는 UTF-8·LF 이고, 사람이 메모장·Excel 로 여는 TXT·km101 JSON·CSV 만 BOM 을 붙인다.
    """
    stem = safe_stem(result['media']['filename'])
    # TXT 머리: 영상 이름, 자막 저장본·목차 revision, 자동 생성 초안 안내, 빈 줄, '[목차]'. 그 뒤로 목차마다
    # '번호. 시작 시각  제목' / '   - 소제목' 줄들 / '   구간 요약' / 빈 줄이 이어진다.
    lines = [result['media']['filename'],
             f"자막 저장본 r{result['source_revision']} · 분석 r{result['analysis_revision']}",
             '자동 생성 초안 · 원문과 대조하여 확인해주세요.', '', '[목차]']
    cues = ['WEBVTT', '']
    for number, chapter in enumerate(result['chapters'], 1):
        lines.append(f"{number}. {clock(chapter['start_ms'])}  {chapter['title']}")
        lines.extend(['   - ' + item for item in chapter.get('subtitle', [])])
        if chapter.get('summary'):
            lines.append('   ' + chapter['summary'])
        lines.append('')
        # VTT 큐 문구에는 '-->'·줄바꿈·HTML 특수문자가 들어가면 안 된다.
        # ('-->' 는 시각 줄로, 빈 줄은 큐의 끝으로, '<'·'&' 는 큐 태그로 읽혀 플레이어가 제목을 깨뜨린다.)
        # 큐 하나는 'chapter-001' 같은 ID 줄, 'HH:MM:SS.mmm --> HH:MM:SS.mmm' 시각 줄, 제목 줄, 빈 줄이다.
        title = chapter['title'].replace('-->', '→').replace('\n', ' ').replace('\r', ' ')
        title = title.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        cues.extend([chapter['id'], f"{clock(chapter['start_ms'])} --> {clock(chapter['end_ms'])}", title, ''])
    files = {
        stem + '.목차.txt': ('\r\n'.join(lines) + '\r\n').encode('utf-8-sig'),
        stem + '.analysis.json': (json.dumps(result, ensure_ascii=False, indent=2) + '\n').encode('utf-8'),
        stem + '.chapters.vtt': ('\n'.join(cues) + '\n').encode('utf-8'),
    }
    if compat is not None:
        # reference 결과 파일(km101.json)과 같은 저장 형식: UTF-8 BOM, 들여쓰기 4
        files[stem + '.json'] = json.dumps(compat, ensure_ascii=False, indent=4).encode('utf-8-sig')
        files[stem + '.csv'] = table_csv(result_table(compat))
    return files


def single_zip(result, compat=None):
    """export_files() 의 파일을 ZIP 하나로 묶은 바이트.

    호출: analysis_routes.download(format=zip → '<이름>.목차.zip'). 인자는 export_files 와 같다.
    출력: DEFLATE 로 압축한 ZIP 바이트(메모리에서 만든다. 목차 파일은 작아 디스크를 거치지 않는다).
    """
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, content in export_files(result, compat).items():
            archive.writestr(name, content)
    return output.getvalue()


def file_manifest(result, paths):
    """일괄 ZIP의 manifest.json 에 넣을 영상별 기록(결과 ID와 파일별 SHA256).

    호출: batch_download._write_analysis_entry(영상마다 한 번, 돌려준 값이 manifest 목록의 항목이 된다).
    입력: result - 저장 형식 목차 결과(analysis_id·revision·media·해시·지문을 읽는다),
          paths - {ZIP 안 경로: 바이트}. '003_강의/강의.목차.txt' 처럼 영상 폴더 접두가 붙은 이름이다.
    출력: JSON 으로 직렬화할 수 있는 사전. files 의 각 항목은 경로·SHA256·바이트 수다.
    왜: 받은 사람이 ZIP 안 파일이 어느 목차 결과(analysis_id·revision·지문)에서 나왔는지, 손상되지 않았는지 확인한다.
    """
    return {'analysis_id': result['analysis_id'], 'analysis_revision': result['analysis_revision'],
            'source_revision': result['source_revision'], 'media': result['media'],
            'snapshot_hash': result['snapshot_hash'], 'pipeline_fingerprint': result['pipeline_fingerprint'],
            'files': [{'path': name, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}
                      for name, data in paths.items()]}
