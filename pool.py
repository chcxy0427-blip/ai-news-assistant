"""Persistent seven-day candidate pool and per-source health.

The pool exists because a single 24-hour search window often cannot satisfy the
requested count. Candidates seen on earlier runs stay available for a week, so the
agent can reuse a real URL it already discovered instead of repeating the same
searches and burning its tool budget.
"""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from sources import canonical, relevance, authority

SCHEMA="""
CREATE TABLE IF NOT EXISTS candidates (
  url TEXT PRIMARY KEY,
  title TEXT NOT NULL DEFAULT '',
  source_name TEXT NOT NULL DEFAULT '',
  source_rank INTEGER NOT NULL DEFAULT 3,
  published_at TEXT NOT NULL DEFAULT '',
  first_seen TEXT NOT NULL,
  last_seen TEXT NOT NULL,
  excerpt TEXT NOT NULL DEFAULT '',
  evidence_level TEXT NOT NULL DEFAULT 'rss_summary');
CREATE INDEX IF NOT EXISTS idx_candidates_published ON candidates(published_at);
CREATE TABLE IF NOT EXISTS source_health (
  name TEXT PRIMARY KEY,
  ok INTEGER NOT NULL DEFAULT 0,
  items INTEGER NOT NULL DEFAULT 0,
  error TEXT NOT NULL DEFAULT '',
  elapsed_ms INTEGER NOT NULL DEFAULT 0,
  checked_at TEXT NOT NULL DEFAULT '');
"""

def _ts(value):
    if not value:return None
    try:
        parsed=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (ValueError,TypeError):return None

class CandidatePool:
    def __init__(self,db_path):
        self.path=Path(db_path)
    def _connect(self):
        connection=sqlite3.connect(self.path,timeout=10)
        connection.row_factory=sqlite3.Row
        return connection
    @contextmanager
    def _session(self):
        connection=self._connect()
        try:
            with connection:yield connection
        finally:connection.close()
    def ensure(self):
        with self._session() as connection:connection.executescript(SCHEMA)
    def remember(self,items,now=None):
        """Store or refresh candidates. Stored article-level evidence is never downgraded."""
        stamp=(now or datetime.now(timezone.utc)).isoformat()
        kept=0
        with self._session() as connection:
            for item in items or []:
                url=canonical(item.get('url','') or '')
                if not url.startswith(('http://','https://')):continue
                title=(item.get('title') or '').strip()[:300]
                excerpt=(item.get('excerpt') or '')[:1800]
                level=item.get('evidence_level') or 'rss_summary'
                published=item.get('published_at') or stamp
                rank=item.get('source_rank') or authority(url)[0]
                name=(item.get('source_name') or '')[:120]
                row=connection.execute('SELECT excerpt,evidence_level,first_seen FROM candidates WHERE url=?',(url,)).fetchone()
                if row:
                    if row['evidence_level']=='article_body' and level!='article_body':level='article_body'
                    if len(row['excerpt'] or '')>len(excerpt):excerpt=row['excerpt']
                    connection.execute('UPDATE candidates SET title=?,source_name=?,source_rank=?,published_at=?,last_seen=?,excerpt=?,evidence_level=? WHERE url=?',(title,name,rank,published,stamp,excerpt,level,url))
                else:
                    connection.execute('INSERT INTO candidates(url,title,source_name,source_rank,published_at,first_seen,last_seen,excerpt,evidence_level) VALUES(?,?,?,?,?,?,?,?,?)',(url,title,name,rank,published,stamp,stamp,excerpt,level))
                kept+=1
        return kept
    def query(self,days=7,text='',topics=None,limit=20,exclude=None):
        seen={canonical(u) for u in (exclude or [])}
        with self._session() as connection:
            rows=connection.execute('SELECT * FROM candidates ORDER BY published_at DESC LIMIT 800').fetchall()
        scored=[]
        for row in rows:
            item=dict(row)
            published=_ts(item['published_at']) or _ts(item['last_seen'])
            if published and published<datetime.now(timezone.utc)-timedelta(days=days):continue
            if item['url'] in seen:continue
            match=relevance(item['title']+' '+item['excerpt'],text,topics)
            item['keyword_hits']=match['hits'];item['matched_terms']=match['matched']
            scored.append(((-match['hits'],item['source_rank'],-(published.timestamp() if published else 0)),item))
        scored.sort(key=lambda pair:pair[0])
        return [item for _,item in scored[:limit]]
    def count(self,days=7):
        horizon=datetime.now(timezone.utc)-timedelta(days=days)
        with self._session() as connection:
            rows=connection.execute('SELECT published_at FROM candidates').fetchall()
        return sum(1 for row in rows if (_ts(row[0]) or datetime.now(timezone.utc))>=horizon)
    def prune(self,days=8):
        """Drop candidates older than the retention window; age is the publish time."""
        cutoff=(datetime.now(timezone.utc)-timedelta(days=days)).isoformat()
        with self._session() as connection:
            return connection.execute('DELETE FROM candidates WHERE published_at<?',(cutoff,)).rowcount
    def record_health(self,rows):
        stamp=datetime.now(timezone.utc).isoformat()
        with self._session() as connection:
            for row in rows or []:
                connection.execute('INSERT OR REPLACE INTO source_health(name,ok,items,error,elapsed_ms,checked_at) VALUES(?,?,?,?,?,?)',(row.get('name',''),1 if row.get('ok') else 0,int(row.get('items') or 0),str(row.get('error') or '')[:80],int(row.get('elapsed_ms') or 0),row.get('checked_at') or stamp))
    def health(self):
        with self._session() as connection:
            rows=connection.execute('SELECT * FROM source_health ORDER BY ok DESC,name').fetchall()
        return [dict(row) for row in rows]
