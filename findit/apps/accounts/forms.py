from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from apps.campuses.models import Campus
from .models import CustomUser


class PublicRegistrationForm(UserCreationForm):
    first_name = forms.CharField(max_length=80, required=True)
    last_name = forms.CharField(max_length=80, required=True)
    email = forms.EmailField(required=True)
    campus = forms.ModelChoiceField(
        queryset=Campus.objects.filter(is_active=True),
        required=True,
        empty_label="Select campus",
    )
    member_type = forms.ChoiceField(
        choices=CustomUser.MemberType.choices,
        required=True,
    )
    university_id = forms.CharField(
        max_length=64,
        required=False,
        label="University / Campus ID Number",
        help_text="Student Registration No., Employee ID, or Visitor Pass reference.",
    )
    phone_number = forms.CharField(max_length=32, required=False)

    class Meta:
        model = CustomUser
        fields = (
            "username",
            "first_name",
            "last_name",
            "email",
            "campus",
            "member_type",
            "university_id",
            "phone_number",
            "password1",
            "password2",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        active_campuses = list(Campus.objects.filter(is_active=True).order_by("id"))
        self.is_single_campus = len(active_campuses) == 1
        self.single_campus = active_campuses[0] if self.is_single_campus else None
        if self.is_single_campus:
            self.fields["campus"].initial = self.single_campus.pk
            self.fields["campus"].required = False
            self.fields["campus"].widget = forms.HiddenInput()

        for field_name, field in self.fields.items():
            if isinstance(field.widget, forms.HiddenInput):
                continue
            css = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            field.widget.attrs.setdefault("class", css)

    def clean_campus(self):
        campus = self.cleaned_data.get("campus")
        if campus:
            return campus
        active_campuses = list(Campus.objects.filter(is_active=True).order_by("id"))
        if len(active_campuses) == 1:
            return active_campuses[0]
        raise forms.ValidationError("Please select an active campus.")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if CustomUser.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email address already exists.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        # Strictly enforce USER role on public registration regardless of payload
        user.role = CustomUser.Role.USER
        user.is_staff = False
        user.is_superuser = False
        user.is_active = True
        user.email = self.cleaned_data["email"].strip().lower()
        if commit:
            user.save()
        return user


class FindItLoginForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].widget.attrs.update(
            {"class": "form-control", "placeholder": "Username or university email"}
        )
        self.fields["password"].widget.attrs.update(
            {"class": "form-control", "placeholder": "Enter password"}
        )


class ProfileUpdateForm(forms.ModelForm):
    class Meta:
        model = CustomUser
        fields = (
            "first_name",
            "last_name",
            "email",
            "phone_number",
            "department",
            "university_id",
            "profile_photo",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["university_id"].label = "University / Employee ID"
        self.fields["department"].label = "Department / School (Optional)"
        for name, field in self.fields.items():
            css = "form-control"
            field.widget.attrs.setdefault("class", css)

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        qs = CustomUser.objects.filter(email__iexact=email).exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("This email address is already in use by another account.")
        return email


class CampusMembershipRequestForm(forms.Form):
    campus = forms.ModelChoiceField(
        queryset=Campus.objects.filter(is_active=True),
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    member_type = forms.ChoiceField(
        choices=CustomUser.MemberType.choices,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    identification_number = forms.CharField(
        max_length=64,
        required=True,
        label="University / Employee / Pass ID",
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Registration No. / Employee ID"}),
    )
    notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        active_campuses = list(Campus.objects.filter(is_active=True).order_by("id"))
        self.is_single_campus = len(active_campuses) == 1
        self.single_campus = active_campuses[0] if self.is_single_campus else None
        if self.is_single_campus:
            self.fields["campus"].initial = self.single_campus.pk
            self.fields["campus"].widget = forms.HiddenInput()

    def clean_campus(self):
        campus = self.cleaned_data.get("campus")
        if campus:
            return campus
        active_campuses = list(Campus.objects.filter(is_active=True).order_by("id"))
        if active_campuses:
            return active_campuses[0]
        raise forms.ValidationError("No active campus is configured.")
