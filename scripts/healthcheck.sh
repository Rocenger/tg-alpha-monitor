#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ ! -f config.json ]]; then
  echo "FAIL: config.json missing"
  exit 1
fi

if [[ ! -f .env ]]; then
  echo "FAIL: .env missing"
  exit 1
fi

python - <<'PY'
import json, os, sqlite3
from pathlib import Path
cfg = json.loads(Path('config.json').read_text())
print('config: ok')
for key in ('TG_API_ID', 'TG_API_HASH'):
    if not any(line.startswith(key + '=') and line.strip() != key + '=' for line in Path('.env').read_text().splitlines()):
        raise SystemExit(f'FAIL: {key} not set in .env')
print('env: ok')
db = Path(cfg.get('db_path', 'storage/messages.db'))
if db.exists():
    conn = sqlite3.connect(db)
    count = conn.execute('select count(*) from messages').fetchone()[0]
    print(f'database: ok messages={count}')
else:
    print('database: not created yet')
PY

echo "healthcheck: ok"
