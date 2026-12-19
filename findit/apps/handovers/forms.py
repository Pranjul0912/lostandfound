from django import forms


def _mark_invalid_fields(form):
    for name in form.errors:
        if name in form.fields:
            existing = form.fields[name].widget.attrs.get("class", "")
            if "is-invalid" not in existing.split():
                form.fields[name].widget.attrs["class"] = f"{existing} is-invalid".strip()


class HandoverConfirmForm(forms.Form):
    handover_code = forms.CharField(
        max_length=16,
        required=True,
        widget=forms.TextInput(
            attrs={
                "class": "form-control font-monospace text-uppercase",
                "placeholder": "Enter 8-character handover verification code",
            }
        ),
    )

    def is_valid(self):
        valid = super().is_valid()
        if not valid:
            _mark_invalid_fields(self)
        return valid


class HandoverScheduleForm(forms.Form):
    meeting_location = forms.CharField(
        max_length=200,
        required=True,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Campus AO Desk / Library Lobby"}),
    )
    scheduled_time = forms.DateTimeField(
        required=False,
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local", "class": "form-control"},
        ),
    )

    def is_valid(self):
        valid = super().is_valid()
        if not valid:
            _mark_invalid_fields(self)
        return valid
