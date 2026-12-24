import logging
import time
import uuid

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from rescue.services import worker

log = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Poll the TMS, open conversations, send reminders, retry parked writes. Safe to run twice."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="run a single round and exit")

    def handle(self, *args, **options):
        holder = uuid.uuid4().hex[:12]
        while True:
            close_old_connections()
            try:
                worker.tick(holder)
            except Exception:  # e.g. the database restarted: log, wait, try again
                log.exception("worker tick failed")
            if options["once"]:
                return
            time.sleep(10)
