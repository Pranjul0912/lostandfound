from django import forms


class ContactRequestForm(forms.Form):
    initial_message = forms.CharField(
        required=True,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Introduce yourself and state your question regarding this item...",
            }
        ),
    )


class MessageForm(forms.Form):
    body = forms.CharField(
        required=True,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 2,
                "placeholder": "Write a message...",
            }
        ),
    )
