"""Pure batch export confirmation plans; database selection stays in the manager."""
import hashlib
import json


def build_plan(batch_id, fmt, encoding, jobs, available, excluded, *, archive_namer, filename):
    key = hashlib.sha256(json.dumps([batch_id, fmt, encoding, jobs],
                                   ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    names = archive_namer(available, 'zip' if fmt == 'analysis' else fmt)
    files = [{'id': job['id'], 'name': job['name'], 'relative_path': job['relative_path'],
              'revision': job['revision'], 'filename': name,
              **({'analysis_id': job['analysis_id'], 'analysis_revision': job['analysis_revision']}
                 if fmt == 'analysis' else {})} for job, name in zip(available, names)]
    archive_job={**(available[0] if available else jobs[0] if jobs else {}), 'name':f'일괄결과-{fmt.upper()}.zip'}
    return {'batch_id': batch_id, 'format': fmt, 'encoding': encoding, 'plan_key': key,
            'archive_filename': filename(archive_job,'zip'),
            'total': len(jobs), 'available': len(files), 'excluded_count': len(excluded),
            'files': files, 'excluded': excluded}
