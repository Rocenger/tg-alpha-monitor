#!/usr/bin/env python3
"""Generate and optionally send Telegram Alpha digests.

This public module reads messages collected by mtproto_monitor.py from SQLite,
builds a privacy-safe summary, optionally asks an OpenAI-compatible LLM to
summarize the window, and can send the result to a Telegram chat via Bot API.

No API keys, private prompts, group IDs, or user-specific scoring rules are
embedded in this file. All secrets are read from .env.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import aiohttp
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "storage" / "messages.db"
DEFAULT_ENV = ROOT / ".env"

URL_RE = re.compile(r"https?://[^\s)\]}>]+")
WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{2,}|[\u4e00-\u9fff]{2,}")
STOP_WORDS = {
    "https", "http", "com", "www", "telegram", "twitter", "status", "from",
    "this", "that", "with", "have", "will", "just", "your", "about", "are",
    "the", "and", "for", "you", "not", "but", "new", "now", "all", "can",
    "一个", "这个", "那个", "不是", "已经", "没有", "可以", "就是", "还是", "我们",
    "他们", "这里", "今天", "现在", "项目", "消息", "频道", "群组",
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def fmt_local(dt: datetime | None) -> str:
    if not dt:
        return "--"
    tz_name = os.getenv("DIGEST_TIMEZONE", "UTC")
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone.utc
    return dt.astimezone(tz).strftime("%m-%d %H:%M")


def compact(text: str, max_len: int = 180) -> str:
    text = " ".join((text or "").split())
    text = URL_RE.sub("[link]", text)
    return text if len(text) <= max_len else text[: max_len - 1] + "…"


def load_json_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(x) for x in value if x]
    try:
        data = json.loads(value)
        if isinstance(data, list):
            return [str(x) for x in data if x]
    except Exception:
        pass
    return []


@dataclass
class DigestWindow:
    start: datetime
    end: datetime

    @classmethod
    def trailing_hours(cls, hours: int) -> "DigestWindow":
        end = utc_now()
        return cls(start=end - timedelta(hours=hours), end=end)


class DigestBuilder:
    def __init__(self, db_path: Path):
        self.db_path = db_path

    def fetch_messages(self, window: DigestWindow, limit: int) -> list[dict[str, Any]]:
        if not self.db_path.exists():
            raise FileNotFoundError(f"Database not found: {self.db_path}. Start the monitor first.")
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT created_at, message_date, chat_id, chat_title, sender_name, message_id,
                   text, contracts_json, tickers_json
            FROM messages
            WHERE COALESCE(message_date, created_at) >= ?
              AND COALESCE(message_date, created_at) < ?
            ORDER BY COALESCE(message_date, created_at) DESC
            LIMIT ?
            """,
            (window.start.isoformat(), window.end.isoformat(), limit),
        ).fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def analyze(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        chat_counter: Counter[str] = Counter()
        contract_counter: Counter[str] = Counter()
        ticker_counter: Counter[str] = Counter()
        keyword_counter: Counter[str] = Counter()
        links: list[str] = []
        samples_by_contract: dict[str, list[dict[str, Any]]] = defaultdict(list)
        samples_by_ticker: dict[str, list[dict[str, Any]]] = defaultdict(list)

        for row in rows:
            title = row.get("chat_title") or str(row.get("chat_id") or "unknown")
            chat_counter[title] += 1
            text = row.get("text") or ""
            contracts = load_json_list(row.get("contracts_json"))
            tickers = load_json_list(row.get("tickers_json"))
            for ca in contracts:
                contract_counter[ca] += 1
                if len(samples_by_contract[ca]) < 3:
                    samples_by_contract[ca].append(row)
            for ticker in tickers:
                ticker = ticker.upper()
                ticker_counter[ticker] += 1
                if len(samples_by_ticker[ticker]) < 3:
                    samples_by_ticker[ticker].append(row)
            for url in URL_RE.findall(text):
                if len(links) < 20:
                    links.append(url)
            for word in WORD_RE.findall(text):
                w = word.lower()
                if w not in STOP_WORDS and len(w) >= 3:
                    keyword_counter[w] += 1

        return {
            "total_messages": len(rows),
            "active_chats": chat_counter,
            "contracts": contract_counter,
            "tickers": ticker_counter,
            "keywords": keyword_counter,
            "links": links,
            "samples_by_contract": samples_by_contract,
            "samples_by_ticker": samples_by_ticker,
        }

    def render_rule_based(self, window: DigestWindow, rows: list[dict[str, Any]], analysis: dict[str, Any]) -> str:
        lines: list[str] = []
        lines.append("📡 TG Alpha Monitor Digest")
        lines.append(f"Window: {fmt_local(window.start)} - {fmt_local(window.end)}")
        lines.append("")
        lines.append("## Overview")
        lines.append(f"- Messages: {analysis['total_messages']}")
        lines.append(f"- Active chats: {len(analysis['active_chats'])}")
        lines.append(f"- Contracts mentioned: {len(analysis['contracts'])}")
        lines.append(f"- Tickers mentioned: {len(analysis['tickers'])}")

        lines.append("")
        lines.append("## Top Sources")
        for title, count in analysis["active_chats"].most_common(8):
            lines.append(f"- {title}: {count}")
        if not analysis["active_chats"]:
            lines.append("- No messages in this window")

        lines.append("")
        lines.append("## Contracts")
        for ca, count in analysis["contracts"].most_common(10):
            sample = analysis["samples_by_contract"].get(ca, [None])[0]
            where = sample.get("chat_title") if sample else "unknown"
            text = compact(sample.get("text") if sample else "", 120)
            lines.append(f"- `{ca}` x{count} · {where} · {text}")
        if not analysis["contracts"]:
            lines.append("- None")

        lines.append("")
        lines.append("## Tickers")
        for ticker, count in analysis["tickers"].most_common(12):
            sample = analysis["samples_by_ticker"].get(ticker, [None])[0]
            where = sample.get("chat_title") if sample else "unknown"
            text = compact(sample.get("text") if sample else "", 100)
            lines.append(f"- ${ticker} x{count} · {where} · {text}")
        if not analysis["tickers"]:
            lines.append("- None")

        lines.append("")
        lines.append("## Hot Keywords")
        kws = [f"{w}({c})" for w, c in analysis["keywords"].most_common(20)]
        lines.append("- " + (", ".join(kws) if kws else "None"))

        lines.append("")
        lines.append("## Recent Samples")
        for row in rows[:8]:
            t = parse_dt(row.get("message_date") or row.get("created_at"))
            lines.append(f"- {fmt_local(t)} · {row.get('chat_title') or 'unknown'} · {compact(row.get('text') or '', 140)}")
        if not rows:
            lines.append("- No recent samples")

        lines.append("")
        lines.append("_Generated locally. Not financial advice._")
        return "\n".join(lines)


def truncate_for_telegram(text: str, max_len: int = 3900) -> str:
    if len(text) <= max_len:
        return text
    return text[: max_len - 80].rstrip() + "\n\n… truncated for Telegram"


async def call_llm(base_report: str, rows: list[dict[str, Any]]) -> str | None:
    if os.getenv("LLM_ENABLED", "false").lower() not in {"1", "true", "yes", "on"}:
        return None
    api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    base_url = (os.getenv("LLM_OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("LLM_PRIMARY_MODEL") or "gpt-4o-mini"
    if not api_key:
        raise RuntimeError("LLM_ENABLED=true but LLM_API_KEY/OPENAI_API_KEY is missing")

    sample_text = "\n".join(
        f"- {r.get('chat_title')}: {compact(r.get('text') or '', 220)}"
        for r in rows[:80]
    )
    prompt = (
        "You are summarizing Telegram group/channel messages for a user. "
        "Do not reveal private chat IDs or secrets. Do not give financial advice. "
        "Return a concise digest with: key narratives, notable contracts/tickers, risks, and follow-up questions.\n\n"
        f"Rule-based stats:\n{base_report}\n\nRecent messages:\n{sample_text}"
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "You write concise, neutral monitoring digests."},
            {"role": "user", "content": prompt},
        ],
        "temperature": float(os.getenv("LLM_TEMPERATURE", "0.2")),
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    async with aiohttp.ClientSession() as session:
        async with session.post(f"{base_url}/chat/completions", headers=headers, json=payload, timeout=120) as resp:
            text = await resp.text()
            if resp.status >= 400:
                raise RuntimeError(f"LLM request failed HTTP {resp.status}: {text[:500]}")
            data = json.loads(text)
            return data["choices"][0]["message"]["content"].strip()


async def send_telegram(text: str) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_HOME_CHANNEL") or os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_HOME_CHANNEL/TELEGRAM_CHAT_ID")
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    chunks = []
    remaining = text
    while remaining:
        chunks.append(remaining[:3900])
        remaining = remaining[3900:]
    async with aiohttp.ClientSession() as session:
        for chunk in chunks:
            payload = {"chat_id": chat_id, "text": chunk, "disable_web_page_preview": True}
            async with session.post(url, data=payload, timeout=60) as resp:
                body = await resp.text()
                if resp.status >= 400:
                    raise RuntimeError(f"Telegram send failed HTTP {resp.status}: {body[:500]}")


async def main() -> None:
    load_dotenv(DEFAULT_ENV)
    parser = argparse.ArgumentParser(description="Build and optionally send TG Alpha Monitor digest")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="SQLite database path")
    parser.add_argument("--hours", type=int, default=int(os.getenv("DIGEST_HOURS", "4")))
    parser.add_argument("--limit", type=int, default=int(os.getenv("DIGEST_LIMIT_MESSAGES", "500")))
    parser.add_argument("--send", action="store_true", help="Send to Telegram via Bot API")
    parser.add_argument("--llm", action="store_true", help="Force LLM summary for this run")
    parser.add_argument("--json", action="store_true", help="Print machine-readable analysis JSON")
    args = parser.parse_args()

    if args.llm:
        os.environ["LLM_ENABLED"] = "true"

    window = DigestWindow.trailing_hours(args.hours)
    builder = DigestBuilder(Path(args.db))
    rows = builder.fetch_messages(window, args.limit)
    analysis = builder.analyze(rows)
    if args.json:
        serializable = {
            "total_messages": analysis["total_messages"],
            "active_chats": analysis["active_chats"].most_common(),
            "contracts": analysis["contracts"].most_common(),
            "tickers": analysis["tickers"].most_common(),
            "keywords": analysis["keywords"].most_common(50),
        }
        print(json.dumps(serializable, ensure_ascii=False, indent=2))
        return

    base_report = builder.render_rule_based(window, rows, analysis)
    llm_report = await call_llm(base_report, rows)
    report = llm_report or base_report
    report = truncate_for_telegram(report)
    print(report)
    if args.send:
        await send_telegram(report)


if __name__ == "__main__":
    asyncio.run(main())
