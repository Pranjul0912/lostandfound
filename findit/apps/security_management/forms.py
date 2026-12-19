from django import forms
from .models import CCTVRequest, SecurityOffice


class CCTVRequestCreateForm(forms.Form):
    security_office = forms.ModelChoiceField(
        queryset=SecurityOffice.objects.none(),
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    cctv_location = forms.CharField(
        max_length=200,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Exact corridor, lobby, entrance gate, or camera zone",
            }
        ),
    )
    time_range_start = forms.DateTimeField(
        widget=forms.DateTimeInput(attrs={"type": "datetime-local", "class": "form-control"}),
    )
    time_range_end = forms.DateTimeField(
        widget=forms.DateTimeInput(attrs={"type": "datetime-local", "class": "form-control"}),
    )
    explanation = forms.CharField(
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Explain movement path, clothing/bag cues, or why footage review is needed...",
            }
        ),
    )

    def __init__(self, *args, campus=None, **kwargs):
        super().__init__(*args, **kwargs)
        if campus:
            self.fields["security_office"].queryset = SecurityOffice.objects.filter(
                campus=campus, is_active=True
            )

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("time_range_start")
        end = cleaned.get("time_range_end")
        if start and end and end <= start:
            self.add_error("time_range_end", "End time must be after start time.")
        return cleaned


class CCTVReviewForm(forms.Form):
    decision = forms.ChoiceField(
        choices=[
            (CCTVRequest.Status.ACCEPTED, "Accept CCTV Investigation"),
            (CCTVRequest.Status.REJECTED, "Reject Request"),
        ],
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    rejection_reason = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 2,
                "placeholder": "Mandatory if rejecting (e.g., outside camera retention window or insufficient zone detail)",
            }
        ),
    )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("decision") == CCTVRequest.Status.REJECTED and not (cleaned.get("rejection_reason") or "").strip():
            self.add_error("rejection_reason", "A reason is required when rejecting a CCTV request.")
        return cleaned


class InvestigationProgressForm(forms.Form):
    new_status = forms.ChoiceField(
        choices=[
            (CCTVRequest.Status.IN_PROGRESS, "Investigation in Progress"),
            (CCTVRequest.Status.FOOTAGE_REVIEWED, "Footage Reviewed"),
            (CCTVRequest.Status.ITEM_FOUND, "Item Found"),
            (CCTVRequest.Status.ITEM_NOT_FOUND, "Item Not Found"),
            (CCTVRequest.Status.COMPLETED, "Completed"),
        ],
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    message = forms.CharField(
        required=True,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Public investigation update or findings summary...",
            }
        ),
    )
    findings_summary = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 2,
                "placeholder": "Official summary of findings visible to the requester",
            }
        ),
    )
    internal_security_notes = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 2,
                "placeholder": "Restricted security camera IDs / internal notes (never visible to requester)",
            }
        ),
    )
    is_visible_to_user = forms.BooleanField(
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )
