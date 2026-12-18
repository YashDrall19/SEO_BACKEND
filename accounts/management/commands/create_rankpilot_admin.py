"""Secure CLI management command to provision an administrator account."""

from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth.password_validation import validate_password

from accounts.models import ADMIN_ROLES, User, UserProfile, UserRole
from core.security.audit import record_audit_event


class Command(BaseCommand):
    help = "Provision a verified administrator account securely via CLI."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument("--password", required=True)
        parser.add_argument("--role", default=UserRole.SUPER_ADMIN, choices=sorted(ADMIN_ROLES))
        parser.add_argument("--full-name", default="RankPilot Admin")

    def handle(self, *args, **options):
        email = options["email"].strip().lower()
        password = options["password"]
        role = options["role"]

        if User.objects.filter(email__iexact=email).exists():
            raise CommandError(f"User with email '{email}' already exists.")

        validate_password(password)
        user = User.objects.create_superuser(email=email, password=password, role=role)
        UserProfile.objects.get_or_create(user=user, defaults={"full_name": options["full_name"]})
        record_audit_event(
            event_type="admin.provisioned_cli",
            actor=user,
            resource_type="user",
            resource_id=user.id,
            metadata={"role": role},
        )
        self.stdout.write(self.style.SUCCESS(f"Created {role} account: {user.email}"))
