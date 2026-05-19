#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

python3 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "Created .env from .env.example. Fill TG_API_ID, TG_API_HASH, and TG_PHONE."
fi

if [[ ! -f config.json ]]; then
  cp config.example.json config.json
  echo "Created config.json from config.example.json. Edit monitored_groups when ready."
fi

mkdir -p storage logs

echo "Install complete. Next:"
echo "  1) edit .env"
echo "  2) source venv/bin/activate && python mtproto_monitor.py setup"
echo "  3) python mtproto_monitor.py list-dialogs"
echo "  4) python mtproto_monitor.py run"
echo "  5) optional digest: python reports/digest.py --hours 4 --send"
