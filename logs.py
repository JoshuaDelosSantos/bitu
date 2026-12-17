"""View or export the request log.

  python logs.py                      # last 24h in the terminal
  python logs.py --last 7d            # last 7 days (units: h, d)
  python logs.py --since 2026-12-01   # from a local date
  python logs.py --last 30d --csv exports/logs.csv
"""

import argparse
import csv
import html
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import config
import db

TZ = ZoneInfo(config.DEFAULT_TZ)
SQLITE_FORMAT = "%Y-%m-%d %H:%M:%S"
CSV_COLUMNS = [
    "date", "chat_id", "username", "event", "query", "topic", "output",
    "tokens_in", "tokens_out", "searches", "cost_usd", "error", "duration_s",
]


def parse_last(value: str) -> timedelta:
    match = re.fullmatch(r"(\d+)([hd])", value.lower())
    if not match:
        raise argparse.ArgumentTypeError("use a number plus h or d, e.g. 24h, 7d, 30d")
    amount, unit = int(match.group(1)), match.group(2)
    return timedelta(hours=amount) if unit == "h" else timedelta(days=amount)


def parse_since(value: str) -> datetime:
    try:
        local_midnight = datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=TZ)
    except ValueError:
        raise argparse.ArgumentTypeError("use YYYY-MM-DD") from None
    return local_midnight.astimezone(timezone.utc)


def local_time(created_at: str) -> datetime:
    return datetime.strptime(created_at, SQLITE_FORMAT).replace(tzinfo=timezone.utc).astimezone(TZ)


def one_line(text: str | None, width: int) -> str:
    if not text:
        return ""
    plain = html.unescape(re.sub(r"<[^>]+>", "", text))
    plain = re.sub(r"\s+", " ", plain).strip()
    return plain if len(plain) <= width else plain[: width - 1] + "…"


def print_table(rows: list[dict]) -> None:
    header = f"{'date':<16} {'user':<11} {'event':<13} {'query':<30} {'output':<50} {'cost':>7}"
    print(header)
    print("-" * len(header))
    for r in rows:
        cost = f"${r['cost_usd']:.3f}" if r["cost_usd"] is not None else ""
        output = r["output"] or (f"[{r['error']}]" if r["error"] else "")
        print(
            f"{local_time(r['created_at']).strftime('%Y-%m-%d %H:%M'):<16} "
            f"{r['chat_id']:<11} {r['event']:<13} {one_line(r['query'], 30):<30} "
            f"{one_line(output, 50):<50} {cost:>7}"
        )
    total = sum(r["cost_usd"] or 0 for r in rows)
    print(f"\n{len(rows)} rows · ${total:.3f} total · times in {config.DEFAULT_TZ}")


def write_csv(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # utf-8-sig so Excel reads accents and symbols correctly
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for r in rows:
            row = {col: r.get(col) for col in CSV_COLUMNS}
            row["date"] = local_time(r["created_at"]).isoformat(timespec="seconds")
            writer.writerow(row)


def main() -> None:
    parser = argparse.ArgumentParser(description="View or export the Bitu request log.")
    recency = parser.add_mutually_exclusive_group()
    recency.add_argument("--last", type=parse_last, metavar="24h|7d|30d", help="default: 24h")
    recency.add_argument("--since", type=parse_since, metavar="YYYY-MM-DD", help="local date")
    parser.add_argument("--csv", type=Path, metavar="FILE", help="write CSV instead of printing")
    args = parser.parse_args()

    if args.since:
        cutoff = args.since
    else:
        cutoff = datetime.now(timezone.utc) - (args.last or timedelta(hours=24))

    db.init()
    rows = db.query_logs(cutoff.strftime(SQLITE_FORMAT))

    if args.csv:
        write_csv(rows, args.csv)
        print(f"Wrote {len(rows)} rows to {args.csv}")
    elif rows:
        print_table(rows)
    else:
        print("No log entries in that period.")


if __name__ == "__main__":
    sys.exit(main())
