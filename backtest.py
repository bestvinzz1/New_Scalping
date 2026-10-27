"""Review observed screener episodes stored in the SQLite database.

Usage examples:
    python backtest.py
    python backtest.py --from-date 2026-10-21 --to-date 2026-10-31
    python backtest.py --ticker BBCA
"""

import argparse
import sqlite3
from datetime import datetime

from core.database import DATABASE_FILE, initialize_database


def parse_args():
    parser = argparse.ArgumentParser(
        description="Review screener entries, exits, and entry-to-exit returns."
    )
    parser.add_argument("--from-date", help="Include entries from YYYY-MM-DD")
    parser.add_argument("--to-date", help="Include entries through YYYY-MM-DD")
    parser.add_argument("--ticker", help="Filter by ticker symbol")
    parser.add_argument(
        "--db-path", default=str(DATABASE_FILE),
        help=f"SQLite file to read (default: {DATABASE_FILE})",
    )
    parser.add_argument(
        "--open-only", action="store_true", help="Show only episodes still open"
    )
    parser.add_argument(
        "--limit", type=int, default=100,
        help="Maximum episode rows to display (default: 100)",
    )
    args = parser.parse_args()

    for label in ("from_date", "to_date"):
        value = getattr(args, label)
        if value:
            try:
                datetime.strptime(value, "%Y-%m-%d")
            except ValueError as exc:
                parser.error(f"--{label.replace('_', '-')} must be YYYY-MM-DD")

    if args.limit < 1:
        parser.error("--limit must be at least 1")
    return args


def main():
    args = parse_args()
    initialize_database(args.db_path)

    clauses = []
    params = []
    if args.from_date:
        clauses.append("date(entry_time) >= date(?)")
        params.append(args.from_date)
    if args.to_date:
        clauses.append("date(entry_time) <= date(?)")
        params.append(args.to_date)
    if args.ticker:
        clauses.append("ticker = ?")
        params.append(args.ticker.strip().upper())
    if args.open_only:
        clauses.append("exit_time IS NULL")

    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    connection = sqlite3.connect(args.db_path)
    try:
        totals = connection.execute(
            f"""SELECT COUNT(*),
                       SUM(CASE WHEN exit_time IS NULL THEN 1 ELSE 0 END),
                       SUM(CASE WHEN return_pct IS NOT NULL THEN 1 ELSE 0 END),
                       SUM(CASE WHEN outcome = 'WIN' THEN 1 ELSE 0 END),
                       AVG(return_pct),
                       MIN(return_pct), MAX(return_pct)
                FROM screener_history{where}""",
            params,
        ).fetchone()

        episodes = connection.execute(
            f"""SELECT ticker, entry_type, entry_time, entry_price, entry_rank,
                       exit_time, exit_price, return_pct, duration_seconds, outcome
                FROM screener_history{where}
                ORDER BY entry_time DESC, id DESC LIMIT ?""",
            params + [args.limit],
        ).fetchall()

        performance_clauses = ["s.event_type IN ('NEW_IN', 'RE_ENTRY')"]
        performance_params = []
        if args.from_date:
            performance_clauses.append("date(s.event_time) >= date(?)")
            performance_params.append(args.from_date)
        if args.to_date:
            performance_clauses.append("date(s.event_time) <= date(?)")
            performance_params.append(args.to_date)
        if args.ticker:
            performance_clauses.append("p.ticker = ?")
            performance_params.append(args.ticker.strip().upper())
        performance = connection.execute(
            """SELECT p.target_seconds,
                      COUNT(*) AS total,
                      SUM(CASE WHEN p.status = 'DONE' AND p.return_pct IS NOT NULL THEN 1 ELSE 0 END) AS measured,
                      SUM(CASE WHEN p.status = 'DONE' AND p.return_pct > 0 THEN 1 ELSE 0 END) AS wins,
                      AVG(CASE WHEN p.status = 'DONE' THEN p.return_pct END) AS avg_return
               FROM signal_performance p
               JOIN signal_events s ON s.id = p.signal_id
               WHERE """ + " AND ".join(performance_clauses) + " GROUP BY p.target_seconds ORDER BY p.target_seconds",
            performance_params,
        ).fetchall()
    finally:
        connection.close()

    total, open_count, scored, wins, avg_return, worst, best = totals
    open_count = open_count or 0
    scored = scored or 0
    wins = wins or 0
    win_rate = wins / scored * 100 if scored else 0

    print("SCREENER BACKTEST - observed episodes")
    print(f"Episodes: {total or 0} | Open: {open_count} | Completed with prices: {scored}")
    if scored:
        print(
            f"Win rate: {win_rate:.1f}% ({wins}/{scored}) | "
            f"Average return: {avg_return:+.2f}% | Best: {best:+.2f}% | Worst: {worst:+.2f}%"
        )
    else:
        print("Win rate and returns will be available after episodes close with valid prices.")

    print("\nForward price checks from saved signals:")
    if performance:
        print("Target  Measured  Win rate  Average return")
        for seconds, total_count, measured, horizon_wins, horizon_avg in performance:
            measured = measured or 0
            horizon_wins = horizon_wins or 0
            horizon_rate = f"{horizon_wins / measured * 100:.1f}%" if measured else "n/a"
            avg_text = f"{horizon_avg:+.2f}%" if horizon_avg is not None else "-"
            print(
                f"{seconds:>4}s   {measured:>4}/{total_count:<4}  "
                f"{horizon_rate:>6}  {avg_text:>14}"
            )
    else:
        print("No matching saved forward price measurements.")

    if not episodes:
        print("No matching screener episodes yet. Run the scanner to start collecting data.")
        return

    print("\nTicker  Type      Entry time           Entry    Exit time            Exit     Return   Result")
    print("-" * 105)
    for row in episodes:
        ticker, kind, entry_time, entry_price, rank, exit_time, exit_price, ret, duration, outcome = row
        entry_text = f"{entry_price:.2f}" if entry_price is not None else "-"
        exit_text = f"{exit_price:.2f}" if exit_price is not None else "-"
        return_text = f"{ret:+.2f}%" if ret is not None else "-"
        rank_text = f" #{rank}" if rank is not None else ""
        print(
            f"{ticker:<7} {kind:<9} {entry_time:<20} {entry_text:>8} "
            f"{(exit_time or 'OPEN'):<20} {exit_text:>8} {return_text:>8} {outcome or 'OPEN'}{rank_text}"
        )

    if total and total > args.limit:
        print(f"\nShowing the newest {args.limit} of {total} matching episodes. Use --limit to show more.")


if __name__ == "__main__":
    main()
