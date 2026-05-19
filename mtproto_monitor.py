#!/usr/bin/env python3
"""Public Telegram MTProto monitor.

A safe, reusable Telethon-based listener for Telegram groups/channels the
configured user account has already joined. It stores messages locally in
SQLite and optionally extracts crypto contract-like strings.

This project intentionally does not bypass Telegram permissions, scrape private
content outside configured scope, or upload messages to third-party services by
default.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import signal
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from telethon import TelegramClient, events
from telethon.errors import SessionPasswordNeededError
from telethon.tl.types import Channel, Chat, User

ROOT = Path(__file__).resolve().parent
DEFAULT_CONFIG = ROOT / "config.json"
DEFAULT_ENV = ROOT / ".env"

SOLANA_CA_RE = re.compile(r"(?<![A-Za-z0-9])[1-9A-HJ-NP-Za-km-z]{32,44}(?:pump)?(?![A-Za-z0-9])")
EVM_CA_RE = re.compile(r"(?<![A-Fa-f0-9])0x[a-fA-F0-9]{40}(?![A-Fa-f0-9])")
TICKER_RE = re.compile(r"(?<![A-Za-z0-9])\$([A-Za-z][A-Za-z0-9]{1,11})(?![A-Za-z0-9])")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Config not found: {path}. Copy config.example.json to config.json first.")
    return json.loads(path.read_text(encoding="utf-8"))


def setup_logging(log_file: str | None = None, level: str = "INFO") -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_file:
        path = Path(log_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(path, encoding="utf-8"))
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )


@dataclass
class MonitorConfig:
    session_name: str = "session_monitor"
    monitored_groups: list[int | str] | None = None
    excluded_groups: list[int | str] | None = None
    excluded_titles: list[str] | None = None
    save_messages: bool = True
    extract_contracts: bool = True
    extract_tickers: bool = True
    db_path: str = "storage/messages.db"
    log_file: str = "logs/monitor.log"
    log_level: str = "INFO"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MonitorConfig":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


class MessageStore:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.ensure_schema()

    def ensure_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                message_date TEXT,
                chat_id TEXT,
                chat_title TEXT,
                sender_id TEXT,
                sender_name TEXT,
                message_id INTEGER,
                text TEXT,
                contracts_json TEXT DEFAULT '[]',
                tickers_json TEXT DEFAULT '[]',
                raw_json TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_messages_date ON messages(message_date DESC);
            CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_unique ON messages(chat_id, message_id);
            """
        )
        self.conn.commit()

    def insert_message(self, row: dict[str, Any]) -> None:
        self.conn.execute(
            """
            INSERT OR IGNORE INTO messages (
                created_at, message_date, chat_id, chat_title, sender_id, sender_name,
                message_id, text, contracts_json, tickers_json, raw_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row.get("created_at"),
                row.get("message_date"),
                str(row.get("chat_id", "")),
                row.get("chat_title"),
                str(row.get("sender_id", "")) if row.get("sender_id") is not None else None,
                row.get("sender_name"),
                row.get("message_id"),
                row.get("text"),
                json.dumps(row.get("contracts", []), ensure_ascii=False),
                json.dumps(row.get("tickers", []), ensure_ascii=False),
                json.dumps(row.get("raw", {}), ensure_ascii=False),
            ),
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()


def normalize_id(value: Any) -> str:
    return str(value)


def extract_contracts(text: str) -> list[str]:
    values = set(EVM_CA_RE.findall(text)) | set(SOLANA_CA_RE.findall(text))
    # Avoid obvious false positives from very long words by keeping unique sorted values.
    return sorted(values)


def extract_tickers(text: str) -> list[str]:
    return sorted({m.group(1).upper() for m in TICKER_RE.finditer(text)})


def entity_title(entity: Any) -> str:
    if isinstance(entity, User):
        return " ".join(x for x in [entity.first_name, entity.last_name] if x) or entity.username or str(entity.id)
    return getattr(entity, "title", None) or getattr(entity, "username", None) or str(getattr(entity, "id", "unknown"))


def should_monitor(chat_id: str, title: str, cfg: MonitorConfig) -> bool:
    monitored = {normalize_id(x) for x in (cfg.monitored_groups or [])}
    excluded = {normalize_id(x) for x in (cfg.excluded_groups or [])}
    excluded_titles = set(cfg.excluded_titles or [])

    if chat_id in excluded:
        return False
    if title in excluded_titles:
        return False
    if monitored and chat_id not in monitored:
        return False
    return True


async def build_client(cfg: MonitorConfig) -> TelegramClient:
    load_dotenv(DEFAULT_ENV)
    api_id = int(os.getenv("TG_API_ID", "0"))
    api_hash = os.getenv("TG_API_HASH", "")
    if not api_id or not api_hash:
        raise RuntimeError("Missing TG_API_ID/TG_API_HASH. Copy .env.example to .env and fill credentials.")
    session_path = ROOT / cfg.session_name
    return TelegramClient(str(session_path), api_id, api_hash)


async def setup_session(cfg: MonitorConfig) -> None:
    client = await build_client(cfg)
    phone = os.getenv("TG_PHONE", "")
    if not phone:
        phone = input("Telegram phone number, e.g. +15551234567: ").strip()
    await client.connect()
    if await client.is_user_authorized():
        print("Session already authorized.")
        await client.disconnect()
        return
    await client.send_code_request(phone)
    code = input("Login code from Telegram: ").strip()
    try:
        await client.sign_in(phone, code)
    except SessionPasswordNeededError:
        password = input("Two-step verification password: ")
        await client.sign_in(password=password)
    me = await client.get_me()
    print(f"Authorized as {entity_title(me)} ({me.id})")
    await client.disconnect()


async def list_dialogs(cfg: MonitorConfig) -> None:
    client = await build_client(cfg)
    await client.start(phone=os.getenv("TG_PHONE") or None)
    async for dialog in client.iter_dialogs():
        entity = dialog.entity
        if isinstance(entity, (Channel, Chat)):
            print(json.dumps({"id": entity.id, "title": entity_title(entity), "type": type(entity).__name__}, ensure_ascii=False))
    await client.disconnect()


async def run_monitor(cfg: MonitorConfig) -> None:
    logger = logging.getLogger("tg-monitor")
    store = MessageStore(ROOT / cfg.db_path) if cfg.save_messages else None
    client = await build_client(cfg)
    stop_event = asyncio.Event()

    def request_stop(*_: Any) -> None:
        logger.info("Stop requested")
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            asyncio.get_running_loop().add_signal_handler(sig, request_stop)
        except NotImplementedError:
            pass

    @client.on(events.NewMessage)
    async def handler(event: events.NewMessage.Event) -> None:
        chat = await event.get_chat()
        sender = await event.get_sender()
        chat_id = normalize_id(getattr(chat, "id", event.chat_id))
        title = entity_title(chat)
        if not should_monitor(chat_id, title, cfg):
            return
        text = event.raw_text or ""
        contracts = extract_contracts(text) if cfg.extract_contracts else []
        tickers = extract_tickers(text) if cfg.extract_tickers else []
        row = {
            "created_at": utc_now_iso(),
            "message_date": event.message.date.isoformat() if event.message.date else None,
            "chat_id": chat_id,
            "chat_title": title,
            "sender_id": getattr(sender, "id", None),
            "sender_name": entity_title(sender) if sender else None,
            "message_id": event.message.id,
            "text": text,
            "contracts": contracts,
            "tickers": tickers,
            "raw": {"out": bool(event.message.out), "mentioned": bool(event.message.mentioned)},
        }
        if store:
            store.insert_message(row)
        marker = ""
        if contracts:
            marker += f" contracts={contracts}"
        if tickers:
            marker += f" tickers={tickers}"
        logger.info("[%s] %s%s", title, text[:180].replace("\n", " "), marker)

    logger.info("Starting Telegram MTProto monitor")
    await client.start(phone=os.getenv("TG_PHONE") or None)
    me = await client.get_me()
    logger.info("Authorized as %s (%s)", entity_title(me), me.id)
    await stop_event.wait()
    await client.disconnect()
    if store:
        store.close()


def load_config(path: Path) -> MonitorConfig:
    data = load_json(path)
    return MonitorConfig.from_dict(data)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Telegram MTProto group/channel monitor")
    parser.add_argument("command", choices=["setup", "list-dialogs", "run"], nargs="?", default="run")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="Path to config.json")
    return parser.parse_args()


async def main() -> None:
    args = parse_args()
    cfg = load_config(Path(args.config))
    setup_logging(cfg.log_file, cfg.log_level)
    if args.command == "setup":
        await setup_session(cfg)
    elif args.command == "list-dialogs":
        await list_dialogs(cfg)
    else:
        await run_monitor(cfg)


if __name__ == "__main__":
    asyncio.run(main())
