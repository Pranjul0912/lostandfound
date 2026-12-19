from django.core.management.base import BaseCommand
from apps.ao_management.services import expire_overdue_assignments


class Command(BaseCommand):
    help = "Expire pending AO assignments whose 24-hour deadline has passed."

    def handle(self, *args, **options):
        count = expire_overdue_assignments()
        self.stdout.write(self.style.SUCCESS(f"Expired {count} overdue AO assignment(s)."))
