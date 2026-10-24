"""Read-only workflow metadata. Subtitle readiness remains jobs.state=completed."""
import json
from .analysis_topics import fingerprint as chapter_fingerprint
from .summary_generation import fingerprint as summary_fingerprint
from .summary_context import chapter_digest


def snapshot(store, batch, analyses, summaries):
    chapter_token = chapter_fingerprint(analyses.model) if analyses else None
    summary_token = summary_fingerprint(summaries.model) if summaries else None
    jobs = []
    with store.connection() as db:
        db.execute('BEGIN')
        for job in batch['jobs']:
            stages = []
            chapters=None
            if analyses:
                run = db.execute('''SELECT state,phase,source_revision,config_fingerprint,error,progress,result
                    FROM analysis_runs WHERE job_id=? ORDER BY analysis_revision DESC LIMIT 1''', (job['id'],)).fetchone()
                pending = db.execute("SELECT blocked_reason FROM analysis_requests WHERE job_id=? AND state='pending' ORDER BY created DESC LIMIT 1", (job['id'],)).fetchone()
                stages.append(stage(run, pending, job, chapter_token, 'chapter'))
                if run and run['state']=='completed': chapters=json.loads(run['result']).get('chapters')
            if summaries:
                run = db.execute('''SELECT state,phase,source_revision,config_fingerprint,error,blocked_reason,finished,result
                    FROM summary_runs WHERE job_id=? ORDER BY summary_revision DESC LIMIT 1''', (job['id'],)).fetchone()
                stages.append(stage(run, None, job, summary_token, 'summary'))
                if run and stages[-1]['state']=='completed':
                    binding=json.loads(run['result']).get('diagnostics',{}).get('chapter_hash')
                    if not chapters or binding!=chapter_digest(chapters):
                        stages[-1].update(state='stale',phase='summary_stale')
            state, phase, error, finished = job['state'], job.get('processing_phase'), job.get('error'), None
            if job['state'] == 'completed':
                active = next((s for s in stages if s['state'] == 'running'), None)
                unfinished = active or next((s for s in stages if s['state'] != 'completed'), None)
                if unfinished:
                    state = {'running':'processing','pending':'queued'}.get(unfinished['state'], unfinished['state'])
                    phase, error = unfinished['phase'], unfinished['error']
                elif len(stages) == 2:
                    state, phase = 'completed', 'completed'
                    finished = stages[-1]['finished']
                else:
                    state, phase = 'unavailable', 'chapter_waiting'
            jobs.append({**job, 'workflow_state':state, 'workflow_phase':phase,
                         'workflow_error':error, 'workflow_finished':finished})
    return {**batch, 'jobs':jobs,
            'workflow_completed':sum(j['workflow_state']=='completed' for j in jobs),
            'workflow_failed':sum(j['workflow_state']=='failed' for j in jobs)}


def stage(run, pending, job, token, kind):
    state, phase, error, finished = 'unavailable', kind+'_waiting', None, None
    if run:
        state, phase, error = run['state'], run['phase'], run['error']
        finished = run['finished'] if kind == 'summary' else None
        if state == 'completed' and (run['source_revision'] != job['revision'] or run['config_fingerprint'] != token):
            state = 'stale'
        if 'blocked_reason' in run.keys() and run['blocked_reason']:
            state = 'blocked'
    if pending is not None:
        state = 'blocked' if pending['blocked_reason'] else 'pending'
        phase = 'waiting_resource' if pending['blocked_reason'] else 'waiting_worker'
    if state in ('pending','queued','unavailable','stale','failed','cancelled','blocked'):
        phase = kind+'_'+('waiting' if state in ('pending','queued','unavailable') else state)
        if kind=='chapter' and state in ('failed','cancelled') and run and run['progress']>=.25:
            phase = 'chapter_titles_'+state
    elif state == 'running':
        phase = ('chapter_titles' if phase in ('loading','chapters','validating') else 'chapter_boundaries') if kind=='chapter' else 'summary_generation'
    return dict(state=state, phase=phase, error=error, finished=finished)
