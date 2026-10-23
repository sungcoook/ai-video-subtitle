"""Recoverable, batch-scoped reset journal. No arbitrary filesystem paths API."""
import hashlib
import json
import os
import re
import shutil
import uuid
from pathlib import Path

from .checkpoints import packed, safe_directory
from .errors import DomainError
from .upload_storage import validate_upload_name


class ResetJobs:
    def __init__(self, store, settings, downloads=None):
        self.store, self.settings, self.downloads = store, settings, downloads
        self.trash = settings.data / 'reset_trash'

    def intent(self, batch_id):
        with self.store.connection() as db:
            row=db.execute('SELECT * FROM reset_intents WHERE batch_id=?',(batch_id,)).fetchone()
            return dict(row) if row else None

    def validate_path(self, path):
        path=Path(path).absolute()
        roots=[self.settings.uploads.absolute(),self.settings.outputs.absolute(),(self.settings.data/'checkpoints').absolute()]
        root=next((r for r in roots if path.is_relative_to(r) and path!=r),None)
        if root is None or path.resolve()!=path:
            raise DomainError('작업 소유 경로 밖이거나 링크 경로여서 초기화하지 않았습니다.',409)
        current=path
        while True:
            if current.is_symlink() or getattr(current,'is_junction',lambda:False)():
                raise DomainError('심볼릭 링크·정션 경로는 초기화할 수 없습니다.',409)
            if current==root: break
            current=current.parent
        paths=[path]
        if path.is_dir():
            for parent, dirs, files in os.walk(path,followlinks=False):
                paths.extend(Path(parent)/name for name in dirs+files)
        for item in paths:
            if item.is_symlink() or getattr(item,'is_junction',lambda:False)():
                raise DomainError('소유 폴더 안의 링크를 확인해주세요. 초기화하지 않았습니다.',409)
            if item.is_file() and item.stat().st_nlink!=1:
                raise DomainError('공유 하드링크 파일은 초기화하지 않습니다.',409)
        return path

    def manifest(self,batch_id):
        batch=self.store.batch(batch_id)
        if batch['state']!='stopped':
            raise DomainError('실제 일시중지 완료 상태에서만 작업을 초기화할 수 있습니다.',409)
        jobs=[self.store.job(j['id']) for j in batch['jobs']]
        if any(j['state'] in ('queued','processing','stop_requested') for j in jobs):
            raise DomainError('추론 정리가 끝난 뒤 초기화해주세요.',409)
        paths=[]
        with self.store.connection() as db:
            db.execute('BEGIN')
            renders=[dict(r) for r in db.execute('SELECT r.* FROM renders r JOIN jobs j ON r.job_id=j.id WHERE j.batch_id=?',(batch_id,))]
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='analysis_runs'").fetchone():
                active=db.execute("SELECT 1 FROM analysis_runs a JOIN jobs j ON j.id=a.job_id WHERE j.batch_id=? AND a.state IN ('queued','running')",(batch_id,)).fetchone()
                if active:
                    raise DomainError('요약·목차 생성을 취소하고 정리가 끝난 뒤 초기화해주세요.',409)
            if any(r['state'] in ('queued','rendering') for r in renders):
                raise DomainError('렌더링이 끝난 뒤 초기화해주세요.',409)
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='summary_runs'").fetchone():
                if db.execute("SELECT 1 FROM summary_runs s JOIN jobs j ON j.id=s.job_id WHERE j.batch_id=? AND s.state IN ('pending','queued','running')", (batch_id,)).fetchone():
                    raise DomainError('전체 요약 생성을 취소하고 정리가 끝난 뒤 초기화해주세요.',409)
            for job in jobs:
                path=Path(job['path']).absolute()
                root=self.settings.uploads.absolute()
                legacy=path.parent==root and path.stem==job['id']
                expected=root/batch_id/job['id']/job['name']
                grouped=(bool(re.fullmatch(r'[A-Za-z0-9_-]{1,128}',job['id']))
                         and path==expected and validate_upload_name(job['name'])==job['name'])
                if (not (legacy or grouped) or path.suffix.lower() not in ('.mp4','.mov','.mkv','.avi','.webm')):
                    raise DomainError('서버가 소유한 업로드 영상이 아니므로 초기화하지 않았습니다.',409)
                # Grouped uploads own their exclusive per-video directory;
                # legacy uploads still own only their individual UUID file.
                owned=path.parent if grouped else path
                self.validate_path(owned)
                if grouped and owned.is_dir() and any(p!=path for p in owned.iterdir()):
                    raise DomainError('영상 폴더에 소유를 확인할 수 없는 파일이 있어 초기화하지 않았습니다.',409)
                other=db.execute('SELECT path FROM jobs WHERE id!=?',(job['id'],)).fetchall()
                if any(Path(r['path']).absolute().is_relative_to(owned) for r in other):
                    raise DomainError('다른 작업이 공유하는 입력 파일은 초기화하지 않습니다.',409)
                paths.extend([owned, safe_directory(self.settings.data/'checkpoints',job['id'])])
            for render in renders:
                if not re.fullmatch(r'[a-f0-9]{32}',render['id']):
                    raise DomainError('렌더 소유 식별자를 확인할 수 없습니다.',409)
                folder=self.settings.outputs/render['id']
                if render['path'] and Path(render['path']).absolute()!=folder.absolute()/'subtitled.mp4':
                    raise DomainError('렌더 경로가 작업 소유 폴더와 다릅니다.',409)
                paths.append(folder)
        for name in [batch_id]+[j['id'] for j in jobs]:
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',name): raise DomainError('작업 식별자가 유효하지 않습니다.',409)
            paths.extend([self.settings.outputs/'model_metadata'/(name+'.json'),
                          self.settings.outputs/'segmentation_metadata'/(name+'.json')])
        if self.downloads:
            with self.downloads.lock:
                for rid,task in self.downloads.tasks.items():
                    if task['batch_id']!=batch_id: continue
                    if task['_leases'] or task['state'] not in ('ready','failed','cancelled','downloaded','expired'):
                        raise DomainError('ZIP 준비·전송이 끝난 뒤 초기화해주세요.',409)
                    if not re.fullmatch(r'[a-f0-9]{32}',rid) or Path(task['_folder']).absolute()!=(self.settings.outputs/'batch_downloads'/rid).absolute():
                        raise DomainError('ZIP의 소유 경로를 확인할 수 없어 초기화하지 않았습니다.',409)
                    paths.append(task['_folder'])
        entries=[]
        for path in sorted(set(paths),key=str):
            path=self.validate_path(path)
            fingerprint=[]
            if path.exists():
                items=[path]+(list(path.rglob('*')) if path.is_dir() else [])
                for item in sorted(items,key=str):
                    stat=item.stat();fingerprint.append([str(item.relative_to(path)) if item!=path else '.',stat.st_size,stat.st_mtime_ns])
            entries.append(dict(path=str(path),fingerprint=fingerprint))
        manifest=dict(batch_id=batch_id,jobs=[[j['id'],j['revision'],j['state']] for j in jobs],entries=entries,
                      names=[j['name'] for j in jobs])
        manifest['plan_key']=hashlib.sha256(packed(manifest).encode()).hexdigest()
        return manifest

    def plan(self,batch_id):
        intent=self.intent(batch_id)
        if intent:
            data=json.loads(intent['content'])
            return dict(batch_id=batch_id,plan_key=data['plan_key'],names=data['names'],
                        reset_complete=intent['state']=='done',retry=intent['state']!='done',
                        warning='현재 작업의 영상·부분/완료 자막·수정본·MP4·ZIP·체크포인트·작업 기록이 영구 삭제됩니다. 복구할 수 없습니다.')
        data=self.manifest(batch_id)
        return dict(batch_id=batch_id,plan_key=data['plan_key'],names=data['names'],reset_complete=False,retry=False,
                    warning='현재 작업의 영상·부분/완료 자막·수정본·MP4·ZIP·체크포인트·작업 기록이 영구 삭제됩니다. 다른 작업·모델·공용 사전·백업·PC 원본은 대상이 아닙니다. 복구할 수 없습니다.')

    def reset(self,batch_id,plan_key):
        intent=self.intent(batch_id)
        if intent and intent['state']=='done': return dict(reset_complete=True,batch_id=batch_id)
        if not intent:
            data=self.manifest(batch_id)
            if data['plan_key']!=plan_key: raise DomainError('초기화 대상이 변경됐습니다. 삭제 내역을 다시 확인해주세요.',409)
            data['trash_id']=uuid.uuid4().hex
            with self.store.connection() as db:
                db.execute('BEGIN IMMEDIATE')
                if db.execute('SELECT state FROM batches WHERE id=?',(batch_id,)).fetchone()['state']!='stopped':
                    raise DomainError('작업 상태가 바뀌어 초기화를 취소했습니다.',409)
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='analysis_runs'").fetchone():
                    active=db.execute("SELECT 1 FROM analysis_runs a JOIN jobs j ON j.id=a.job_id WHERE j.batch_id=? AND a.state IN ('queued','running')",(batch_id,)).fetchone()
                    if active:
                        raise DomainError('요약·목차 생성을 취소하고 정리가 끝난 뒤 초기화해주세요.',409)
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='summary_runs'").fetchone():
                    if db.execute("SELECT 1 FROM summary_runs s JOIN jobs j ON j.id=s.job_id WHERE j.batch_id=? AND s.state IN ('pending','queued','running')", (batch_id,)).fetchone():
                        raise DomainError('전체 요약 생성을 취소하고 정리가 끝난 뒤 초기화해주세요.',409)
                db.execute("INSERT INTO reset_intents VALUES (?,'moving',?,NULL)",(batch_id,packed(data)))
                db.execute("UPDATE batches SET state='resetting' WHERE id=?",(batch_id,))
        else:
            data=json.loads(intent['content'])
            if data['plan_key']!=plan_key: raise DomainError('초기화 확인 정보가 다릅니다.',409)
        return self.finish(batch_id)

    def finish(self,batch_id):
        intent=self.intent(batch_id); data=json.loads(intent['content'])
        if intent['state']=='done': return dict(reset_complete=True,batch_id=batch_id)
        try:
            folder=safe_directory(self.trash,data['trash_id'])
            folder.mkdir(parents=True,exist_ok=True)
            if intent['state']=='moving':
                for index,entry in enumerate(data['entries']):
                    source=self.validate_path(entry['path']); target=folder/str(index)
                    if source.exists():
                        if target.exists() or target.is_symlink() or getattr(target,'is_junction',lambda:False)():
                            raise OSError('source and quarantine both exist')
                        source.rename(target)
                with self.store.connection() as db:
                    db.execute('BEGIN IMMEDIATE')
                    db.execute("UPDATE reset_intents SET state='deleting' WHERE batch_id=?",(batch_id,))
                    for table in ('inference_checkpoints','revisions','segments','renders','recognition_originals'):
                        db.execute(f'DELETE FROM {table} WHERE job_id IN (SELECT id FROM jobs WHERE batch_id=?)',(batch_id,))
                    db.execute('DELETE FROM jobs WHERE batch_id=?',(batch_id,))
                    db.execute("UPDATE reset_intents SET state='purging',error=NULL WHERE batch_id=?",(batch_id,))
            # Verify the resolved quarantine stays under our dedicated root
            # before recursive deletion. Never follow a link in the trash.
            if folder.resolve()!=folder.absolute() or folder.parent.resolve()!=self.trash.resolve():
                raise OSError('unsafe quarantine')
            for parent,dirs,files in os.walk(folder,followlinks=False):
                for name in dirs+files:
                    path=Path(parent)/name
                    if path.is_symlink() or getattr(path,'is_junction',lambda:False)(): raise OSError('quarantine link')
            shutil.rmtree(folder)
            with self.store.connection() as db:
                db.execute('BEGIN IMMEDIATE')
                db.execute('DELETE FROM batches WHERE id=?',(batch_id,))
                db.execute("UPDATE reset_intents SET state='done',error=NULL WHERE batch_id=?",(batch_id,))
            # Delete only the now-empty batch container, never any extra files.
            # Old flat uploads have no container and need no migration.
            try:
                safe_directory(self.settings.uploads,batch_id).rmdir()
            except (OSError,DomainError):
                pass
            if self.downloads:
                with self.downloads.lock:
                    for rid in [k for k,t in self.downloads.tasks.items() if t['batch_id']==batch_id]: del self.downloads.tasks[rid]
            return dict(reset_complete=True,batch_id=batch_id)
        except Exception:
            with self.store.connection() as db:
                db.execute("UPDATE batches SET state='reset_failed' WHERE id=?",(batch_id,))
                db.execute("UPDATE reset_intents SET error=? WHERE batch_id=?",('작업 초기화를 완료하지 못했습니다. 디스크·권한 확인 후 같은 작업 초기화를 재시도해주세요.',batch_id))
            raise DomainError('작업 초기화를 완료하지 못했습니다. 데이터 정리 기록은 보존됐습니다. 디스크·권한 확인 후 작업 초기화를 재시도해주세요.',503) from None

    def recover(self):
        with self.store.connection() as db:
            ids=[r['batch_id'] for r in db.execute("SELECT batch_id FROM reset_intents WHERE state!='done'")]
        for bid in ids:
            try: self.finish(bid)
            except DomainError: pass  # persisted reset_failed remains visible
