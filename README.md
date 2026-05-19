# TG Alpha Monitor Public

A safe, reusable Telegram MTProto group/channel monitor built with Telethon.

It listens to Telegram groups/channels that **your own Telegram account has already joined**, stores messages locally in SQLite, and optionally extracts crypto contract-like strings and tickers.

## What it does

- Login with Telegram MTProto using your own `api_id` / `api_hash`.
- Listen to configured groups/channels or all joined dialogs.
- Store messages in local SQLite.
- Extract common crypto signals:
  - EVM addresses: `0x...`
  - Solana-like addresses
  - `$TICKER` mentions
- Generate optional digest reports from the local database.
- Optionally send digests through a Telegram Bot.
- Optionally summarize digests through an OpenAI-compatible LLM API.
- Run under systemd with crash restart.
- Keep secrets local by default.

## What it does not do

- It does **not** bypass Telegram permissions.
- It does **not** read groups/channels your account cannot access.
- It does **not** publish your session, database, or messages.
- It does **not** submit data to an LLM unless you explicitly enable `LLM_ENABLED=true` or pass `--llm`.
- It does **not** trade or send messages by default.

## Security warning

Telegram `*.session` files are sensitive login material. Treat them like passwords.

Never commit or share:

- `.env`
- `*.session`
- `*.session-journal`
- `storage/*.db`
- logs containing private messages

This repo's `.gitignore` excludes those files.

## Quick start

```bash
git clone <your-repo-url> tg-alpha-monitor-public
cd tg-alpha-monitor-public
bash scripts/install.sh
```

Edit `.env`:

```env
TG_API_ID=123456
TG_API_HASH=your_api_hash
TG_PHONE=+15551234567
```

Get credentials from <https://my.telegram.org> → API development tools.

Login:

```bash
source venv/bin/activate
python mtproto_monitor.py setup
```

List joined groups/channels:

```bash
python mtproto_monitor.py list-dialogs
```

Edit `config.json` and add IDs to `monitored_groups`, or leave it empty to listen to every joined group/channel except exclusions.

Run foreground:

```bash
python mtproto_monitor.py run
```

Generate a local digest from recent messages:

```bash
python reports/digest.py --hours 4
```

Send the digest through a Telegram Bot:

```bash
python reports/digest.py --hours 4 --send
```

Use optional LLM summarization:

```bash
LLM_ENABLED=true python reports/digest.py --hours 4 --llm
```

## systemd user service

Install:

```bash
mkdir -p ~/.config/systemd/user
cp systemd/tg-alpha-monitor.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable tg-alpha-monitor.service
systemctl --user start tg-alpha-monitor.service
```

Check status/logs:

```bash
systemctl --user status tg-alpha-monitor.service
journalctl --user -u tg-alpha-monitor.service -f
```

Optional digest timer:

```bash
cp systemd/tg-alpha-digest.service systemd/tg-alpha-digest.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now tg-alpha-digest.timer
systemctl --user list-timers tg-alpha-digest.timer
```

The timer runs every 4 hours by default. Edit `systemd/tg-alpha-digest.service` or use your own cron/systemd schedule to change the interval.

If your server may reboot without an SSH session, enable lingering:

```bash
sudo loginctl enable-linger "$USER"
```

## Configuration

`config.json`:

```json
{
  "session_name": "session_monitor",
  "monitored_groups": [],
  "excluded_groups": [],
  "excluded_titles": [],
  "save_messages": true,
  "extract_contracts": true,
  "extract_tickers": true,
  "db_path": "storage/messages.db",
  "log_file": "logs/monitor.log",
  "log_level": "INFO"
}
```

Notes:

- `monitored_groups: []` means monitor all accessible group/channel dialogs.
- Fill `monitored_groups` to restrict scope.
- Use `excluded_groups` / `excluded_titles` to suppress noisy or private chats.

## Digest reports

`reports/digest.py` reads `storage/messages.db` and produces a neutral monitoring summary.

Examples:

```bash
# Print a rule-based digest
python reports/digest.py --hours 4

# Print machine-readable stats
python reports/digest.py --hours 4 --json

# Send through Bot API
python reports/digest.py --hours 4 --send

# Force LLM summary for this run
python reports/digest.py --hours 4 --llm --send
```

Required for `--send`:

```env
TELEGRAM_BOT_TOKEN=
TELEGRAM_HOME_CHANNEL=
```

Optional LLM settings:

```env
LLM_ENABLED=false
LLM_OPENAI_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=
LLM_PRIMARY_MODEL=gpt-4o-mini
LLM_TEMPERATURE=0.2
```

The digest module deliberately contains no private API keys, no embedded group IDs, and no user-specific trading rules.

## Query the database

Recent messages:

```bash
sqlite3 storage/messages.db "select message_date, chat_title, text from messages order by id desc limit 10;"
```

Messages with extracted contracts:

```bash
sqlite3 storage/messages.db "select message_date, chat_title, contracts_json, text from messages where contracts_json != '[]' order by id desc limit 20;"
```

## Health check

```bash
bash scripts/healthcheck.sh
```

## Hermes Skill

A reusable Hermes Skill is included at:

```text
skills/telegram-mtproto-monitor/SKILL.md
```

Copy that directory to `~/.hermes/skills/devops/telegram-mtproto-monitor` or publish it with this project so Hermes agents can help users deploy and troubleshoot the service.

## Roadmap ideas

- PostgreSQL backend.
- Web dashboard.
- Per-source retention policy.
- Exporters for CSV/JSON.

## License

MIT
