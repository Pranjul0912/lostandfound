from django import forms
from .models import AOAssignment


class AOResponseForm(forms.Form):
    status = forms.ChoiceField(
        choices=[
            (AOAssignment.Status.FOUND, "Item Found in Office"),
            (AOAssignment.Status.NOT_FOUND, "Not Found"),
            (AOAssignment.Status.MORE_INFO, "More Information Required"),
        ],
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    remarks = forms.CharField(
        required=True,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Record search details, desk check notes, or pickup instructions...",
            }
        ),
    )
    storage_note = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Optional shelf / locker bin reference if item located",
            }
        ),
    )
