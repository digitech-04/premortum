CREATE TABLE users (
 id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, password TEXT NOT NULL,
 name TEXT NOT NULL DEFAULT '', profile TEXT NOT NULL DEFAULT '{}', role TEXT NOT NULL DEFAULT 'user'
 CHECK(role IN ('user','admin')), plan TEXT NOT NULL DEFAULT 'free'
 CHECK(plan IN ('free','pro','team')), created_at INTEGER NOT NULL
);
CREATE TABLE sessions (
 token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 csrf TEXT NOT NULL, expires INTEGER NOT NULL
);
CREATE INDEX sessions_user ON sessions(user_id);
CREATE TABLE projects (
 id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 title TEXT NOT NULL, data TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('draft','active','archived')),
 revision INTEGER NOT NULL DEFAULT 1, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
);
CREATE INDEX projects_owner ON projects(user_id,state,updated_at);
CREATE TABLE documents (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
 name TEXT NOT NULL, content TEXT NOT NULL, bytes INTEGER NOT NULL, created_at INTEGER NOT NULL
);
CREATE INDEX documents_project ON documents(project_id);
CREATE TABLE jobs (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
 user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, request_key TEXT NOT NULL,
 fingerprint TEXT NOT NULL, snapshot TEXT NOT NULL, seed INTEGER NOT NULL, iterations INTEGER NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('queued','running','completed','failed','cancelled')),
 attempts INTEGER NOT NULL DEFAULT 0, available INTEGER NOT NULL, lease TEXT, expires INTEGER,
 created_at INTEGER NOT NULL, finished_at INTEGER, UNIQUE(user_id,request_key)
);
CREATE INDEX jobs_queue ON jobs(status,available,expires);
CREATE INDEX jobs_owner ON jobs(user_id,created_at);
CREATE INDEX jobs_project ON jobs(project_id,created_at);
CREATE TABLE events (
 id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
 message TEXT NOT NULL, created_at INTEGER NOT NULL
);
CREATE INDEX events_job ON events(job_id,id);
CREATE TABLE reports (
 id TEXT PRIMARY KEY, job_id TEXT UNIQUE NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
 project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
 data TEXT NOT NULL, score INTEGER NOT NULL, created_at INTEGER NOT NULL
);
CREATE INDEX reports_project ON reports(project_id,created_at);
CREATE TABLE scenarios (
 id TEXT PRIMARY KEY, report_id TEXT NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
 changes TEXT NOT NULL, result TEXT NOT NULL, created_at INTEGER NOT NULL
);
CREATE INDEX scenarios_report ON scenarios(report_id,created_at);
CREATE TABLE shares (
 id TEXT PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL, report_id TEXT NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
 expires INTEGER NOT NULL, created_at INTEGER NOT NULL
);
CREATE INDEX shares_report ON shares(report_id);
CREATE TABLE risk_reviews (
 report_id TEXT NOT NULL REFERENCES reports(id) ON DELETE CASCADE, risk_id TEXT NOT NULL,
 status TEXT NOT NULL, note TEXT NOT NULL, deadline TEXT, updated_at INTEGER NOT NULL,
 PRIMARY KEY(report_id,risk_id)
);
CREATE TABLE billing_events (
 id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 plan TEXT NOT NULL, created_at INTEGER NOT NULL
);
CREATE TABLE audit (
 id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 action TEXT NOT NULL, entity TEXT NOT NULL, created_at INTEGER NOT NULL
);
CREATE INDEX audit_owner ON audit(user_id,created_at);
CREATE TABLE rate_limits (
 bucket TEXT NOT NULL, period INTEGER NOT NULL, count INTEGER NOT NULL,
 PRIMARY KEY(bucket,period)
);
