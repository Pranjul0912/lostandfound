from django import forms
from apps.reports.models import LostReport
from .models import OwnershipClaim


class OwnershipClaimForm(forms.Form):
    lost_report = forms.ModelChoiceField(
        queryset=LostReport.objects.none(),
        required=False,
        empty_label="Optional: link one of your lost item reports",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    ownership_explanation = forms.CharField(
        required=True,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Explain when and where you lost this item and why you believe it is yours...",
            }
        ),
    )
    private_evidence = forms.CharField(
        required=True,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Private proof (serial number, lock-screen wallpaper, receipt details, contents inside)... Visible only to the reviewer and admin.",
            }
        ),
    )
    distinctive_features = forms.CharField(
        required=True,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 2,
                "placeholder": "Scratches, stickers, engravings, case marks, or accessories...",
            }
        ),
    )
    additional_notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2}),
    )

    def __init__(self, *args, user=None, campus=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user and campus:
            self.fields["lost_report"].queryset = LostReport.objects.filter(
                reporter=user, campus=campus
            ).exclude(status=LostReport.Status.RECOVERED)

    def is_valid(self):
        valid = super().is_valid()
        if not valid:
            for name in self.errors:
                if name in self.fields:
                    existing = self.fields[name].widget.attrs.get("class", "")
                    if "is-invalid" not in existing.split():
                        self.fields[name].widget.attrs["class"] = f"{existing} is-invalid".strip()
        return valid


class ClaimReviewForm(forms.Form):
    new_status = forms.ChoiceField(
        choices=[
            (OwnershipClaim.Status.UNDER_REVIEW, "Mark Under Review / Request Info"),
            (OwnershipClaim.Status.APPROVED, "Approve Claim & Initiate Handover"),
            (OwnershipClaim.Status.REJECTED, "Reject Claim"),
            (OwnershipClaim.Status.DISPUTED, "Flag as Disputed"),
        ],
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    note = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 2,
                "placeholder": "Review notes or mandatory reason if rejecting/disputing...",
            }
        ),
    )
    meeting_location = forms.CharField(
        required=False,
        max_length=200,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Suggested campus handover desk or office (if approving)",
            }
        ),
    )

    def clean(self):
        cleaned = super().clean()
        new_status = cleaned.get("new_status")
        note = (cleaned.get("note") or "").strip()
        if new_status in (OwnershipClaim.Status.REJECTED, OwnershipClaim.Status.DISPUTED) and not note:
            self.add_error("note", "A clear reason is required when rejecting or disputing a claim.")
        return cleaned

    def is_valid(self):
        valid = super().is_valid()
        if not valid:
            for name in self.errors:
                if name in self.fields:
                    existing = self.fields[name].widget.attrs.get("class", "")
                    if "is-invalid" not in existing.split():
                        self.fields[name].widget.attrs["class"] = f"{existing} is-invalid".strip()
        return valid
