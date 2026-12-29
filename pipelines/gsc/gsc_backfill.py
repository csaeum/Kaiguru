import datetime as dt
from dateutil.relativedelta import relativedelta
from gsc_pipeline import run


def month_ranges(months_back: int = 16):
    today = dt.date.today()
    newest = today - dt.timedelta(days=3)
    oldest = today - relativedelta(months=months_back)
    ranges = []
    cursor = oldest.replace(day=1)
    while cursor <= newest:
        next_month = (cursor + relativedelta(months=1)).replace(day=1)
        month_end = next_month - dt.timedelta(days=1)
        start = max(cursor, oldest)
        end = min(month_end, newest)
        if start <= end:
            ranges.append((start.isoformat(), end.isoformat()))
        cursor = next_month
    return ranges


if __name__ == "__main__":
    ranges = month_ranges(16)
    print(f"Backfill über {len(ranges)} Monate: {ranges[0][0]} .. {ranges[-1][1]}\n")
    for i, (start, end) in enumerate(ranges, 1):
        print(f"[{i}/{len(ranges)}] Lade {start} .. {end} ...")
        run(start, end)
    print("\nBackfill abgeschlossen.")
