# This file is part of Kaiguru.
#
# (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
#
# Proprietary, all rights reserved (see LICENSE).
"""Lock file so that only one Screaming Frog crawl runs at a time (issue #456).

A second parallel start would not only double the load, a second licence container
registers a new device ID and got the licence flagged once already (see handbook,
"Sitecrawl: Lizenz und Fehler Lease Invalid"). flock is released by the kernel when the
process dies, so a crashed run never leaves a stale lock behind.
"""

import fcntl
import os
from contextlib import contextmanager

LOCK_PATH = os.environ.get("SITECRAWL_LOCK_FILE", "/root/.ScreamingFrogSEOSpider/crawl.lock")


class CrawlLocked(RuntimeError):
    """Another crawl currently holds the lock."""


@contextmanager
def crawl_lock(path: str | None = None):
    path = path or LOCK_PATH
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise CrawlLocked(f"Ein anderer Sitecrawl laeuft bereits (Sperrdatei {path})") from None
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
