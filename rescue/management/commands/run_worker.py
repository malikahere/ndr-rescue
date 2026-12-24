import logging
import time
import uuid

import requests
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections, connection

from rescue.services import nudge, worker

log = logging.getLogger(__name__)
BUSY_SECONDS = 10


class Command(BaseCommand):
    help = "Poll the TMS, open conversations, send reminders, retry parked writes. Safe to run twice."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="run a single round and exit")

    def handle(self, *args, **options):
        holder = uuid.uuid4().hex[:12]
        while True:
            close_old_connections()
            busy = False
            try:
                worker.tick(holder)
                busy = worker.has_work_soon()
            except Exception:  # e.g. the database restarted: log, wait, try again
                log.exception("worker tick failed")
            if options["once"]:
                return
            if busy:
                time.sleep(BUSY_SECONDS)
            else:
                connection.close()  # let a serverless database go to sleep
                self.idle()

    def idle(self):
        """Sleep until the next scheduled round, or until the web process nudges us."""
        started = time.time()
        while time.time() - started < settings.IDLE_SECONDS:
            time.sleep(5)
            if nudge.last() > started:
                break
        self.keep_awake()

    def keep_awake(self):
        """Free web hosts stop a service after 15 quiet minutes; one request to ourselves prevents it."""
        if settings.SITE_URL and settings.KEEP_AWAKE:
            try:
                requests.get(f"{settings.SITE_URL}/ping", timeout=20)
            except requests.RequestException:
                log.info("keep-awake ping failed")
