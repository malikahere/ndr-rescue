from django.conf import settings
from django.core.management.base import BaseCommand
from django.urls import reverse

from rescue.services.worker import pilot_tenant
from rescue.tms import TmsClient, TmsError, TmsUnavailable
from rescue.views.api import webhook_token


class Command(BaseCommand):
    help = "Tell the TMS where to send ndr.created events. Needs SITE_URL."

    def handle(self, *args, **options):
        tenant = pilot_tenant()
        if not settings.SITE_URL or not tenant:
            self.stdout.write("SITE_URL or TMS tenant missing, webhook not registered (polling still works)")
            return
        try:
            TmsClient(tenant).register_webhook(settings.SITE_URL + reverse("tms-webhook", args=[webhook_token()]))
            self.stdout.write("webhook registered")
        except (TmsError, TmsUnavailable) as exc:
            self.stdout.write(f"webhook not registered: {exc} (polling still works)")
