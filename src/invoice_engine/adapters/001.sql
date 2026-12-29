CREATE TABLE IF NOT EXISTS jobs(
 id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL, digest TEXT NOT NULL,
 policy BLOB NOT NULL, catalog TEXT NOT NULL, mode TEXT NOT NULL,
 created TEXT NOT NULL, updated TEXT NOT NULL, status TEXT NOT NULL, version INTEGER DEFAULT 0,
 attempt INTEGER DEFAULT 0, lease TEXT, expiry REAL DEFAULT 0, error TEXT,
 request_key TEXT, duplicate TEXT, business TEXT, facts TEXT, usage TEXT, summary TEXT,
 UNIQUE(owner,request_key)
);
CREATE INDEX IF NOT EXISTS recent ON jobs(owner,created DESC,id DESC);
CREATE INDEX IF NOT EXISTS queue ON jobs(status,expiry);
CREATE INDEX IF NOT EXISTS content ON jobs(owner,digest);
CREATE INDEX IF NOT EXISTS business_key ON jobs(owner,business);
CREATE TABLE IF NOT EXISTS revisions(
 job TEXT REFERENCES jobs(id), version INTEGER, result TEXT NOT NULL, facts TEXT NOT NULL,
 PRIMARY KEY(job,version)
);
CREATE TABLE IF NOT EXISTS events(
 seq INTEGER PRIMARY KEY, job TEXT REFERENCES jobs(id), created TEXT, kind TEXT, payload TEXT
);
CREATE INDEX IF NOT EXISTS timeline ON events(job,seq);
CREATE TABLE IF NOT EXISTS completions(
 job TEXT REFERENCES jobs(id),version INTEGER,event_id TEXT UNIQUE, body TEXT,
 PRIMARY KEY(job,version)
);
PRAGMA user_version=2;
