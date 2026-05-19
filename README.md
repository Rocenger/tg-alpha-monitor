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
- Run under systemd with crash restart.
- Keep secrets local by default.

## What it does not do

- It does **not** bypass Telegram permissions.
- It does **not** read groups/channels your account cannot access.
- It does **not** publish your session, database, or messages.
- It does **not** submit data to an LLM by default.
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

- Optional Bot delivery of digests.
- Optional LLM summaries.
- PostgreSQL backend.
- Web dashboard.
- Per-source retention policy.
- Exporters for CSV/JSON.

## License

MIT
