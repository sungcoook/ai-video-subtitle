"""Online SQLite backup to a NEW file, then validate the isolated snapshot.

Usage: python scripts/backup_workspace.py SOURCE DESTINATION
No Store initialization, migrations or writes to SOURCE are performed.
"""
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path


def inspect_database(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as db:
        integrity = [r[0] for r in db.execute('PRAGMA integrity_check')]
        foreign_keys = len(db.execute('PRAGMA foreign_key_check').fetchall())
        revisions = db.execute('''SELECT count(*) FROM jobs j WHERE j.revision !=
            coalesce((SELECT max(r.revision) FROM revisions r WHERE r.job_id=j.id),0)''').fetchone()[0]
        invalid_times = db.execute('SELECT count(*) FROM segments WHERE start<0 OR start>=end').fetchone()[0]
        outside = db.execute('''SELECT count(*) FROM segments s JOIN jobs j ON j.id=s.job_id
            WHERE j.duration>0 AND s.end>j.duration+.001''').fetchone()[0]
        overlap = db.execute('''SELECT count(*) FROM (SELECT start,
            lag(end) OVER(PARTITION BY job_id ORDER BY sequence) AS previous FROM segments)
            WHERE start<previous-.001''').fetchone()[0]
        empty = db.execute("SELECT count(*) FROM segments WHERE trim(original_text)=''").fetchone()[0]
        return dict(integrity=integrity, foreign_key_errors=foreign_keys,
                    revision_errors=revisions, invalid_segment_times=invalid_times,
                    business_warnings=dict(outside_duration=outside, overlap=overlap, empty_original=empty))


def backup_database(source, destination):
    source, destination = Path(source).absolute(), Path(destination).absolute()
    if not source.is_file() or source.is_symlink():
        raise ValueError('Source must be an existing regular database')
    for part in (destination.parent, *destination.parent.parents):
        if part.is_symlink() or (hasattr(part, 'is_junction') and part.is_junction()):
            raise ValueError('Linked destination directories are not supported')
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation: never overwrite a database, backup, or link.
    with destination.open('xb'):
        pass
    # Failed copies are retained for diagnosis; success is reported only after
    # SQLite backup and integrity validation finish. Never use a failed copy.
    with closing(sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True)) as src:
        with closing(sqlite3.connect(destination)) as dst:
            src.backup(dst, pages=256)
    result = inspect_database(destination)
    if result['integrity'] != ['ok'] or any(result[k] for k in
            ('foreign_key_errors', 'revision_errors', 'invalid_segment_times')):
        raise ValueError('Backup validation failed; retained snapshot needs investigation')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    print(json.dumps(backup_database(args.source, args.destination)))
