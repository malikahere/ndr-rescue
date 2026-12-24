import os

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Create or update the console logins: ops (desk) and lead (desk + brand settings)."

    def handle(self, *args, **options):
        for username, variable, is_lead in [("ops", "OPS_PASSWORD", False), ("lead", "LEAD_PASSWORD", True)]:
            password = os.environ.get(variable)
            if not password:
                self.stdout.write(f"{variable} is not set, skipping {username}")
                continue
            user, _ = User.objects.get_or_create(username=username)
            user.is_staff = is_lead
            user.set_password(password)
            user.save()
            self.stdout.write(f"{username} ready")
