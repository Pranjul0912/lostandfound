import os
from datetime import timedelta
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone
from PIL import Image, UnidentifiedImageError


def validate_uploaded_image(uploaded_file):
    if not uploaded_file:
        return

    max_bytes = getattr(settings, "MAX_UPLOAD_IMAGE_BYTES", 5 * 1024 * 1024)
    if uploaded_file.size > max_bytes:
        raise ValidationError("Image file size cannot exceed 5 MB.")

    ext = os.path.splitext(uploaded_file.name)[1].lower()
    allowed_exts = getattr(settings, "ALLOWED_IMAGE_EXTENSIONS", {".jpg", ".jpeg", ".png", ".webp"})
    if ext not in allowed_exts:
        raise ValidationError("Unsupported image extension. Allowed: JPG, JPEG, PNG, WEBP.")

    content_type = getattr(uploaded_file, "content_type", "")
    allowed_types = getattr(
        settings, "ALLOWED_IMAGE_CONTENT_TYPES", {"image/jpeg", "image/png", "image/webp"}
    )
    if content_type and content_type.lower() not in allowed_types:
        raise ValidationError("Unsupported image content type. Allowed: JPEG, PNG, WEBP.")

    try:
        uploaded_file.seek(0)
        img = Image.open(uploaded_file)
        img.verify()
        uploaded_file.seek(0)
    except (UnidentifiedImageError, Exception) as exc:
        raise ValidationError("Uploaded file is not a valid or safe image.") from exc


def validate_not_future_date(value):
    # Permit +1 day tolerance over UTC server date to accommodate client timezones ahead of UTC
    if value and value > (timezone.localdate() + timedelta(days=1)):
        raise ValidationError("Date cannot be in the future.")
