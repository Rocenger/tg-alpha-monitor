---
name: telegram-mtproto-monitor
description: Use when deploying, configuring, operating, or troubleshooting a Telethon-based Telegram MTProto group/channel monitoring service with local storage, optional crypto signal extraction, and systemd supervision.
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [telegram, mtproto, telethon, monitoring, systemd, sqlite, crypto]
    related_skills: [telegram-bot-conflict-debugging]
---

# Telegram MTProto Monitor

## Overview

This skill helps deploy and operate a Telegram MTProto monitoring service using Telethon. The service logs in as a normal Telegram user account, listens only to groups/channels that account can already access, stores messages locally, and can optionally extract crypto contracts and ticker mentions.

Use MTProto user-client monitoring when a bot cannot be added to a target group/channel or cannot see historical/regular messages due to Telegram bot privacy limitations.

## Safety Model

- Monitor only groups/channels the configured Telegram account has joined.
- Do not bypass Telegram permissions.
- Never commit `.env`, `*.session`, `*.session-journal`, SQLite databases, QR codes, or logs with private messages.
- Prefer a dedicated Telegram account, not a main personal account.
- Keep storage local unless the user explicitly opts into external APIs or LLM summaries.
- Default to read-only listening. Do not send group messages unless explicitly requested.

## When to Use

Use this skill when the user wants to:

- Listen to Telegram groups/channels with a user account instead of a Bot.
- Collect messages into SQLite for later search or analysis.
- Extract crypto contract addresses, Solana-style addresses, EVM addresses, or `$TICKER` mentions.
- Run the listener reliably under systemd.
- Debug Telethon session/login/service failures.
- Package the monitor as an open-source reusable project.

Do not use this skill for:

- Groups/channels the user is not authorized to access.
- Credential/session extraction.
- Spam, mass messaging, or evading Telegram restrictions.

## Minimal Project Layout

```text
tg-alpha-monitor-public/
├── README.md
├── .env.example
├── config.example.json
├── .gitignore
├── requirements.txt
├── mtproto_monitor.py
├── reports/
│   └── digest.py
├── scripts/
│   ├── install.sh
│   ├── healthcheck.sh
│   └── send_digest.sh
├── systemd/
│   ├── tg-alpha-monitor.service
│   ├── tg-alpha-digest.service
│   └── tg-alpha-digest.timer
├── storage/
│   └── .gitkeep
└── logs/
    └── .gitkeep
```

## Credentials

Tell the user to create Telegram API credentials:

1. Open <https://my.telegram.org>.
2. Login with the Telegram phone number.
3. Open `API development tools`.
4. Create an app, for example:
   - App title: `TG Monitor`
   - Short name: `tgmonitor`
   - Platform: `Desktop`
5. Copy `api_id` and `api_hash` into `.env`.

`.env.example`:

```env
TG_API_ID=
TG_API_HASH=
TG_PHONE=

# Optional digest delivery
TELEGRAM_BOT_TOKEN=
TELEGRAM_HOME_CHANNEL=

# Optional OpenAI-compatible LLM digest summary
LLM_ENABLED=false
LLM_OPENAI_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=
LLM_PRIMARY_MODEL=gpt-4o-mini
```

## Configuration

`config.example.json`:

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

Rules:

- `monitored_groups: []` means monitor all accessible group/channel dialogs.
- Add IDs to `monitored_groups` to enforce a strict allowlist.
- Add IDs or titles to exclusions to suppress noisy/private sources.

## Install

```bash
git clone <repo-url> tg-alpha-monitor-public
cd tg-alpha-monitor-public
bash scripts/install.sh
```

Then edit `.env` and `config.json`.

## Login and Discover Dialogs

Login once:

```bash
source venv/bin/activate
python mtproto_monitor.py setup
```

List joined groups/channels:

```bash
python mtproto_monitor.py list-dialogs
```

Copy desired IDs into `config.json`.

## Run

Foreground:

```bash
source venv/bin/activate
python mtproto_monitor.py run
```

systemd user service:

```bash
mkdir -p ~/.config/systemd/user
cp systemd/tg-alpha-monitor.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable tg-alpha-monitor.service
systemctl --user start tg-alpha-monitor.service
```

Status and logs:

```bash
systemctl --user status tg-alpha-monitor.service
journalctl --user -u tg-alpha-monitor.service -f
```

If the service must survive logout/reboot:

```bash
sudo loginctl enable-linger "$USER"
```

## Digest Reports

Generate a digest from recent SQLite messages:

```bash
source venv/bin/activate
python reports/digest.py --hours 4
```

Send with Telegram Bot API:

```bash
python reports/digest.py --hours 4 --send
```

Use optional OpenAI-compatible LLM summarization:

```bash
LLM_ENABLED=true python reports/digest.py --hours 4 --llm --send
```

Run every 4 hours with systemd timer:

```bash
cp systemd/tg-alpha-digest.service systemd/tg-alpha-digest.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now tg-alpha-digest.timer
```

Keep the public digest neutral: do not embed private group IDs, user-specific trading rules, or private model/API keys in code.

## Database Inspection

Recent messages:

```bash
sqlite3 storage/messages.db "select message_date, chat_title, text from messages order by id desc limit 10;"
```

Messages with contracts:

```bash
sqlite3 storage/messages.db "select message_date, chat_title, contracts_json, text from messages where contracts_json != '[]' order by id desc limit 20;"
```

Per-chat counts:

```bash
sqlite3 storage/messages.db "select chat_title, count(*) from messages group by chat_id order by count(*) desc;"
```

## Troubleshooting

### `Missing TG_API_ID/TG_API_HASH`

`.env` is missing or empty. Copy `.env.example` to `.env` and fill values from my.telegram.org.

### Login code does not arrive

- Confirm `TG_PHONE` includes country code.
- Check the official Telegram app for service messages.
- Retry `python mtproto_monitor.py setup` after a short delay.

### Two-step verification required

The setup command prompts for the 2FA password. Never store the 2FA password in the repo.

### `database is locked`

Only run one monitor process against the same SQLite DB. Stop duplicate foreground/systemd processes.

### Service exits immediately

Run foreground first:

```bash
source venv/bin/activate
python mtproto_monitor.py run
```

Then inspect:

```bash
journalctl --user -u tg-alpha-monitor.service -n 100 --no-pager
```

### No messages appear

- Verify the account is joined to the target groups/channels.
- Run `python mtproto_monitor.py list-dialogs`.
- If `monitored_groups` is non-empty, confirm IDs match exactly.
- Check `excluded_groups` and `excluded_titles`.

## Open-Source Release Checklist

Before publishing, verify:

- [ ] `.gitignore` excludes `.env`, `*.session`, databases, logs, QR codes, backups, and virtualenvs.
- [ ] Only `.env.example` and `config.example.json` are committed.
- [ ] No real group IDs, private channel titles, API hashes, Bot tokens, or session files are present.
- [ ] README explains safety boundaries and authorized use.
- [ ] systemd unit uses a generic path or documents required path changes.
- [ ] Installation works from a fresh clone.

## Verification Checklist

- [ ] `python -m py_compile mtproto_monitor.py` passes.
- [ ] `bash scripts/install.sh` creates venv and example config.
- [ ] `python mtproto_monitor.py setup` creates a session locally.
- [ ] `python mtproto_monitor.py list-dialogs` lists accessible groups/channels.
- [ ] `python mtproto_monitor.py run` logs incoming messages.
- [ ] `bash scripts/healthcheck.sh` passes after setup.
- [ ] `git status --ignored` confirms secrets are ignored.
