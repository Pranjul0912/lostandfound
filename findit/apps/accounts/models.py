from django.contrib.auth.models import AbstractUser
from django.db import models
from apps.campuses.models import Campus, TimeStampedModel
from .validators import validate_uploaded_image


class CustomUser(AbstractUser):
    class Role(models.TextChoices):
        USER = "USER", "Campus Member"
        AO_OFFICER = "AO_OFFICER", "AO Officer"
        SECURITY_OFFICER = "SECURITY_OFFICER", "Security Officer"
        ADMIN = "ADMIN", "Administrator"

    class MemberType(models.TextChoices):
        STUDENT = "STUDENT", "Student"
        FACULTY = "FACULTY", "Faculty"
        STAFF = "STAFF", "Staff"
        GUEST = "GUEST", "Guest"

    email = models.EmailField(unique=True)
    role = models.CharField(
        max_length=24,
        choices=Role.choices,
        default=Role.USER,
        db_index=True,
    )
    member_type = models.CharField(
        max_length=16,
        choices=MemberType.choices,
        default=MemberType.STUDENT,
    )
    campus = models.ForeignKey(
        Campus,
        on_delete=models.PROTECT,
        related_name="users",
        null=True,
        blank=True,
    )
    university_id = models.CharField(max_length=64, blank=True)
    phone_number = models.CharField(max_length=32, blank=True)
    department = models.CharField(max_length=120, blank=True)
    profile_photo = models.ImageField(
        upload_to="profiles/",
        blank=True,
        null=True,
        validators=[validate_uploaded_image],
    )
    is_campus_verified = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date_joined"]
        indexes = [
            models.Index(fields=["role", "campus", "is_active"]),
        ]

    @property
    def display_name(self) -> str:
        full = self.get_full_name().strip()
        return full if full else self.username

    @property
    def is_portal_admin(self) -> bool:
        return self.role == self.Role.ADMIN or self.is_superuser

    def __str__(self) -> str:
        return f"{self.display_name} ({self.get_role_display()})"


class CampusMembership(TimeStampedModel):
    class VerificationStatus(models.TextChoices):
        PENDING = "PENDING", "Pending Verification"
        VERIFIED = "VERIFIED", "Verified"
        REJECTED = "REJECTED", "Rejected"

    user = models.ForeignKey(
        CustomUser,
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    campus = models.ForeignKey(
        Campus,
        on_delete=models.PROTECT,
        related_name="memberships",
    )
    member_type = models.CharField(
        max_length=16,
        choices=CustomUser.MemberType.choices,
        default=CustomUser.MemberType.STUDENT,
    )
    identification_number = models.CharField(max_length=64, blank=True)
    verification_status = models.CharField(
        max_length=16,
        choices=VerificationStatus.choices,
        default=VerificationStatus.PENDING,
        db_index=True,
    )
    verified_by = models.ForeignKey(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="verified_memberships",
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "campus"],
                name="uniq_user_campus_membership",
            )
        ]

    def __str__(self) -> str:
        return f"{self.user.username} @ {self.campus.code} [{self.verification_status}]"
