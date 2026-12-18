from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models

from core.models import TimeStampedUUIDModel
from core.validators import validate_phone_number


class UserRole(models.TextChoices):
    SUPER_ADMIN = "super_admin", "Super Admin"
    ADMIN = "admin", "Admin"
    BRAND_OWNER = "brand_owner", "Brand Owner"
    FREELANCER = "freelancer", "Freelancer"
    PROJECT_MEMBER = "project_member", "Project Member"


PUBLIC_REGISTRATION_ROLES = frozenset(
    {UserRole.BRAND_OWNER, UserRole.FREELANCER}
)
ADMIN_ROLES = frozenset({UserRole.ADMIN, UserRole.SUPER_ADMIN})


class AccountMode(models.TextChoices):
    BRAND = "brand", "Brand"
    FREELANCER = "freelancer", "Freelancer"


class UserManager(BaseUserManager):
    """Custom manager using email as the unique login identifier."""

    use_in_migrations = True

    def _create_user(self, email: str, password: str | None, **extra_fields):
        if not email:
            raise ValueError("An email address is required.")
        email = self.normalize_email(email).lower()
        user = self.model(email=email, **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_user(self, email: str, password: str | None = None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        role = extra_fields.get("role", UserRole.BRAND_OWNER)
        if role in ADMIN_ROLES:
            raise ValueError("Public user creation cannot assign administrative roles.")
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email: str, password: str, **extra_fields):
        extra_fields["is_staff"] = True
        extra_fields["is_superuser"] = True
        extra_fields["is_active"] = True
        extra_fields["is_email_verified"] = True
        extra_fields.setdefault("role", UserRole.SUPER_ADMIN)
        if extra_fields.get("role") not in ADMIN_ROLES:
            raise ValueError("Superuser must have an admin or super_admin role.")
        return self._create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin, TimeStampedUUIDModel):
    """Custom RankPilot User model with RBAC, lockout protection, and MFA support."""

    email = models.EmailField(unique=True, db_index=True)
    phone = models.CharField(max_length=20, blank=True, default="", validators=[validate_phone_number])
    role = models.CharField(
        max_length=24,
        choices=UserRole.choices,
        default=UserRole.BRAND_OWNER,
        db_index=True,
    )
    is_active = models.BooleanField(default=False)
    is_staff = models.BooleanField(default=False)
    is_email_verified = models.BooleanField(default=False)
    is_phone_verified = models.BooleanField(default=False)

    mfa_enabled = models.BooleanField(default=False)
    mfa_secret_encrypted = models.TextField(blank=True, default="")

    failed_login_attempts = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)

    credits = models.PositiveIntegerField(default=0)
    deleted_at = models.DateTimeField(null=True, blank=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    class Meta:
        indexes = [
            models.Index(fields=["email", "is_active"]),
            models.Index(fields=["role"]),
        ]

    @property
    def is_admin_role(self) -> bool:
        return self.role in ADMIN_ROLES

    def __str__(self) -> str:
        return self.email


class UserProfile(TimeStampedUUIDModel):
    """Extended onboarding, brand, and user preferences."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    full_name = models.CharField(max_length=150, blank=True, default="")
    company = models.CharField(max_length=150, blank=True, default="")
    designation = models.CharField(max_length=120, blank=True, default="")
    mode = models.CharField(
        max_length=20,
        choices=AccountMode.choices,
        default=AccountMode.BRAND,
    )
    site_url = models.URLField(max_length=500, blank=True, default="")
    niche = models.CharField(max_length=150, blank=True, default="")
    active_project_id = models.UUIDField(null=True, blank=True)
    settings = models.JSONField(default=dict, blank=True)

    def __str__(self) -> str:
        return f"Profile({self.user.email})"


class EmailVerificationToken(TimeStampedUUIDModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="email_tokens")
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)


class PhoneVerificationCode(TimeStampedUUIDModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="phone_codes")
    code_hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)


class PasswordResetToken(TimeStampedUUIDModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="password_reset_tokens")
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)


class UserSession(TimeStampedUUIDModel):
    """Tracks issued refresh token JTIs for session listing & revocation."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="sessions")
    jti = models.CharField(max_length=64, db_index=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=512, blank=True, default="")
    last_seen_at = models.DateTimeField(auto_now=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["user", "revoked_at"]),
        ]
