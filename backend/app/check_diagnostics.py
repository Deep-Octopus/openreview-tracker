"""Persistent, redacted check failures for logs and the management console."""
import math
from .openreview_sessions import RequestFailure, LABELS


def initialize(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS check_errors (
        id INTEGER PRIMARY KEY AUTOINCREMENT, paper TEXT NOT NULL, occurred_at REAL NOT NULL,
        category TEXT NOT NULL, endpoint TEXT NOT NULL, http_status INTEGER,
        retry_after REAL, error_type TEXT, resolved_at REAL);
        CREATE INDEX IF NOT EXISTS check_errors_paper ON check_errors(paper,id);
    ''')


def details(exc):
    if isinstance(exc,RequestFailure):return exc.as_dict()
    category='invalid_data' if isinstance(exc,ValueError) else 'internal'
    return {'category':category,'summary':LABELS[category],'endpoint':'local','http_status':None,
            'retry_after':None,'error_type':type(exc).__name__}


def record(db,paper,error,now):
    db.execute('INSERT INTO check_errors(paper,occurred_at,category,endpoint,http_status,retry_after,error_type) VALUES (?,?,?,?,?,?,?)',
               (paper,now,error['category'],error['endpoint'],error['http_status'],error['retry_after'],error['error_type']))
    db.execute('DELETE FROM check_errors WHERE id NOT IN (SELECT id FROM check_errors ORDER BY id DESC LIMIT 500)')


def resolved(db,paper,now):
    db.execute('UPDATE check_errors SET resolved_at=? WHERE paper=? AND resolved_at IS NULL',(now,paper))


def latest(db):
    try:
        rows=db.execute('SELECT e.paper,e.occurred_at,e.category,e.endpoint,e.http_status,e.retry_after,e.error_type,e.resolved_at FROM check_errors e JOIN (SELECT paper,MAX(id) AS id FROM check_errors GROUP BY paper) last ON e.id=last.id').fetchall()
    except Exception:return {}
    result={}
    for row in rows:
        paper,occurred,category,endpoint,status,wait,kind,recovered=row
        result[paper]={'occurred_at':occurred,'category':category,'summary':LABELS.get(category,LABELS['internal']),
                       'endpoint':endpoint,'http_status':status,'retry_after':wait,'error_type':kind,'resolved_at':recovered}
    return result


def retry_delay(error, failures, interval):
    category = error.get('category')
    if category == 'rate_limit':
        base = max(1, math.ceil(error.get('retry_after') or 60) + 1)
        if error.get('endpoint') == '/login':
            backoff = min(1800, 60 * 2 ** min(max(0, failures - 1), 5))
            return max(base, backoff)
        return base
    if category == 'mfa_required':
        # Local circuit breaker blocks any /login network request; poll local cache
        # at a bounded interval so interactive 2FA verification resumes promptly.
        return min(interval, 60)
    if category in {'network', 'timeout', 'upstream'}:
        return min(interval, 300, 60 * 2 ** min(max(0, failures - 1), 3))
    return interval
