import datetime as dt

from cron_status import track
from gsc_pipeline import run


@track("gsc-daily", "GSC taeglicher Import", "0 0 6 * * *")
def main() -> None:
    end = (dt.date.today() - dt.timedelta(days=2)).isoformat()
    start = (dt.date.today() - dt.timedelta(days=5)).isoformat()
    print(f"Täglicher Lauf {start} .. {end}")
    run(start, end)


if __name__ == "__main__":
    main()
