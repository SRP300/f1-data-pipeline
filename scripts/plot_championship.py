#!/usr/bin/env python3
"""
Plot F1 championship progression from mart_championship_progression.

Standalone script — no project imports.  Runs headless (Agg backend)
so it works on containers without a display server.

Usage:
    python3 scripts/plot_championship.py
    python3 scripts/plot_championship.py --season 2024 --top 10
"""

import argparse
import pathlib

import duckdb
import matplotlib
matplotlib.use("Agg")  # headless — MUST precede pyplot import
import matplotlib.pyplot as plt  # noqa: E402


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Plot F1 championship progression from DuckDB mart.",
    )
    parser.add_argument(
        "--season",
        type=int,
        default=2025,
        help="Season year to plot (default: 2025)",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=5,
        help="Number of top drivers to show (default: 5)",
    )
    parser.add_argument(
        "--db",
        type=str,
        default="data/f1.duckdb",
        help="Path to DuckDB file (default: data/f1.duckdb)",
    )
    parser.add_argument(
        "--out",
        type=str,
        default=None,
        help="Output PNG path (default: charts/championship_<season>.png)",
    )
    return parser.parse_args()


def main() -> None:
    """Query the mart table and produce a championship progression chart."""
    args = parse_args()

    if args.out is None:
        args.out = f"charts/championship_{args.season}.png"

    # ── Query ────────────────────────────────────────────────────────
    con = duckdb.connect(args.db, read_only=True)

    rows = con.execute(
        """
        select
            round,
            driver_id,
            cumulative_points
        from marts.mart_championship_progression
        where season = ?
        order by round, driver_id
        """,
        [args.season],
    ).fetchall()

    if not rows:
        con.close()
        print(f"No data found for season {args.season}.")
        return

    # Find the maximum round to identify final standings.
    max_round = max(r[0] for r in rows)

    # Final cumulative points per driver → pick top N.
    final_points: dict[str, float] = {}
    for rnd, driver, pts in rows:
        if rnd == max_round:
            final_points[driver] = pts

    top_drivers = sorted(final_points, key=final_points.get, reverse=True)[
        : args.top
    ]

    # Build per-driver series: {driver_id: ([rounds], [points])}.
    series: dict[str, tuple[list[int], list[float]]] = {
        d: ([], []) for d in top_drivers
    }
    for rnd, driver, pts in rows:
        if driver in series:
            series[driver][0].append(rnd)
            series[driver][1].append(pts)

    con.close()

    # ── Plot ─────────────────────────────────────────────────────────
    fig, ax = plt.subplots(figsize=(10, 6))

    for driver in top_drivers:
        rounds, points = series[driver]
        ax.plot(rounds, points, marker="o", markersize=4, linewidth=2, label=driver)

    ax.set_xlabel("Round")
    ax.set_ylabel("Cumulative Points")
    ax.set_title(f"F1 {args.season} Championship Progression")

    # Integer x-ticks only.
    all_rounds = sorted({r[0] for r in rows})
    ax.set_xticks(all_rounds)

    ax.legend(loc="upper left", framealpha=0.9)
    ax.grid(True, linestyle="--", alpha=0.4)
    fig.tight_layout()

    # ── Save ─────────────────────────────────────────────────────────
    out_path = pathlib.Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=150)
    plt.close(fig)

    # ── Summary ──────────────────────────────────────────────────────
    print(f"Chart saved to {out_path}")
    print(f"\nFinal top-{args.top} standings — {args.season} season:")
    print(f"{'Pos':<5} {'Driver':<25} {'Points':>8}")
    print("-" * 40)
    for pos, driver in enumerate(top_drivers, start=1):
        print(f"{pos:<5} {driver:<25} {final_points[driver]:>8.1f}")


if __name__ == "__main__":
    main()
