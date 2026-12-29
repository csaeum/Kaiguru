# This file is part of Kaiguru.
#
# (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
#
# Proprietary, all rights reserved (see LICENSE).
"""
Taeglicher Ofelia-Job fuer die GSC-KI-Daten (Issue #215).

Bewusst getrennt von gsc_daily.py: Ein API-Fehler auf der KI-Seite faerbt den Web-Import nicht
rot und umgekehrt, beide Jobs haben ihren eigenen Eintrag in shared.cf_cron_status.
"""

import datetime as dt

from cron_status import track
from gsc_ai import default_window, run


@track("gsc-ai-daily", "GSC KI-Daten taeglicher Import", "0 15 6 * * *")
def main() -> None:
    start, end = default_window(dt.date.today())
    print(f"Täglicher Lauf {start} .. {end}")
    run(start, end)


if __name__ == "__main__":
    main()
