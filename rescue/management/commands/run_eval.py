"""Outcome accuracy on scripted customer conversations (G1).

    python manage.py run_eval eval/data/sample_conversations.jsonl
    python manage.py run_eval eval/data/dev_*.jsonl --failures

Runs in a throwaway in-memory database against the fake TMS, which fails 10% of calls and loses
the response to 15% of successful writes, so accuracy already includes write-back correctness.
"""
import glob
import json
import logging

from django.core.management.base import BaseCommand
from django.db import connection
from django.test import override_settings

from rescue.models import Conversation
from rescue.services import metrics
from rescue.simulation import scoring
from rescue.simulation.fake_tms import FakeTms


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument("files", nargs="+")
        parser.add_argument("--failures", action="store_true", help="print transcripts of wrong conversations")
        parser.add_argument("--calm", action="store_true", help="no injected TMS failures")
        parser.add_argument("--json", help="also write the summary here")
        parser.add_argument("--llm", action="store_true", help="allow real LLM calls (needs a key in .env)")

    def handle(self, *args, files, **options):
        logging.disable(logging.WARNING)
        cases = []
        for name in sorted(f for pattern in files for f in glob.glob(pattern)):
            with open(name, encoding="utf-8") as handle:
                cases += [json.loads(line) for line in handle if line.strip()]
        fake = FakeTms(*((0, 0) if options["calm"] else (0.10, 0.15)))
        connection.settings_dict["TEST"]["NAME"] = None  # in memory
        connection.creation.create_test_db(verbosity=0, autoclobber=True)
        overrides = {} if options["llm"] else {"GROQ_API_KEY": "", "ANTHROPIC_API_KEY": ""}
        with fake.installed(), override_settings(**overrides):
            runs = []
            for index, case in enumerate(cases):
                run = scoring.play(case, fake, index)
                run["problem"] = scoring.judge(run)
                runs.append(run)
            numbers = metrics.summary(Conversation.objects.all())
        self.report(runs, options)
        cost = numbers["cost"]
        self.stdout.write(
            f"\ncost: {cost['messages']} messages Rs {cost['whatsapp']} + {cost['llm_calls']} LLM calls Rs {cost['llm']}, "
            f"{numbers['rescued']} deliveries booked = Rs {numbers['cost_per_rescue']} per rescue (failed and silent chats included)")

    def report(self, runs, options):
        if options["failures"]:
            for run in runs:
                if run["problem"]:
                    self.stdout.write(f"\n--- {run['case']['conversation_id']} gold={run['case']['gold']} GOT {run['problem']}")
                    for who, text in run["transcript"][1:]:
                        self.stdout.write(f"  {who:8} {text!r}")
        summary = scoring.table(runs)
        for (dimension, value), (right, total) in sorted(summary.items()):
            self.stdout.write(f"{dimension:9} {value:15} {right:4}/{total:<4} {right / total:6.1%}")
        if options["json"]:
            data = {f"{d}:{v}": {"right": r, "total": t} for (d, v), (r, t) in sorted(summary.items())}
            with open(options["json"], "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2)
