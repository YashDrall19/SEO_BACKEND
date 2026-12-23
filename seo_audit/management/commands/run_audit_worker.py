import time

from django.core.management.base import BaseCommand
from django.db import OperationalError, close_old_connections

from seo_audit.enquiry_audit import execute_enquiry_audit


class Command(BaseCommand):
    help = "Process queued website audit enquiries from MariaDB."

    def add_arguments(self, parser):
        parser.add_argument(
            "--once",
            action="store_true",
            help="Process at most one queued audit and exit.",
        )

    def handle(self, *args, **options):
        while True:
            close_old_connections()
            try:
                report = execute_enquiry_audit()
            except OperationalError:
                if options["once"]:
                    raise
                self.stderr.write("Database unavailable. Retrying in 10 seconds.")
                time.sleep(10)
                continue
            if report:
                self.stdout.write(f"Audit {report.pk} {report.status}")
            if options["once"]:
                return
            if not report:
                time.sleep(3)
