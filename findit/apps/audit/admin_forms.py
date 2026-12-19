from django import forms
from apps.accounts.models import CustomUser
from apps.ao_management.models import AOOffice
from apps.campuses.models import Campus
from apps.categories.models import Category
from apps.locations.models import CampusLocation
from apps.security_management.models import SecurityOffice


class PrivilegedUserCreateForm(forms.Form):
    username = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"class": "form-control"}))
    first_name = forms.CharField(max_length=80, widget=forms.TextInput(attrs={"class": "form-control"}))
    last_name = forms.CharField(max_length=80, widget=forms.TextInput(attrs={"class": "form-control"}))
    email = forms.EmailField(widget=forms.EmailInput(attrs={"class": "form-control"}))
    password = forms.CharField(widget=forms.PasswordInput(attrs={"class": "form-control"}))
    role = forms.ChoiceField(choices=CustomUser.Role.choices, widget=forms.Select(attrs={"class": "form-select"}))
    campus = forms.ModelChoiceField(
        queryset=Campus.objects.filter(is_active=True),
        required=True,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    ao_office = forms.ModelChoiceField(
        queryset=AOOffice.objects.filter(is_active=True),
        required=False,
        empty_label="Only if AO Officer",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    security_office = forms.ModelChoiceField(
        queryset=SecurityOffice.objects.filter(is_active=True),
        required=False,
        empty_label="Only if Security Officer",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    employee_or_badge_id = forms.CharField(
        max_length=64,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Employee ID / Badge Number"}),
    )

    def clean(self):
        cleaned = super().clean()
        role = cleaned.get("role")
        campus = cleaned.get("campus")
        ao_office = cleaned.get("ao_office")
        sec_office = cleaned.get("security_office")

        if role == CustomUser.Role.AO_OFFICER:
            if not ao_office:
                self.add_error("ao_office", "AO Office is required for AO Officers.")
            elif campus and ao_office.campus_id != campus.id:
                self.add_error("ao_office", "AO Office must belong to the selected campus.")
        if role == CustomUser.Role.SECURITY_OFFICER:
            if not sec_office:
                self.add_error("security_office", "Security Office is required for Security Officers.")
            elif campus and sec_office.campus_id != campus.id:
                self.add_error("security_office", "Security Office must belong to the selected campus.")
        return cleaned


class CampusForm(forms.ModelForm):
    class Meta:
        model = Campus
        fields = (
            "name",
            "code",
            "institution_label",
            "departments_summary",
            "service_hours",
            "address",
            "city",
            "state",
            "contact_email",
            "contact_phone",
            "support_notice",
            "description",
            "is_active",
        )
        widgets = {
            "support_notice": forms.Textarea(attrs={"rows": 2}),
            "description": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            css = "form-check-input" if isinstance(field.widget, forms.CheckboxInput) else "form-control"
            field.widget.attrs.setdefault("class", css)


class AOOfficeForm(forms.ModelForm):
    class Meta:
        model = AOOffice
        fields = (
            "campus",
            "name",
            "code",
            "building",
            "floor",
            "office_room",
            "operating_hours",
            "email",
            "phone",
            "office_notes",
            "is_active",
        )
        widgets = {"office_notes": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if isinstance(field.widget, forms.CheckboxInput):
                css = "form-check-input"
            elif isinstance(field.widget, forms.Select):
                css = "form-select"
            else:
                css = "form-control"
            field.widget.attrs.setdefault("class", css)


class SecurityOfficeForm(forms.ModelForm):
    class Meta:
        model = SecurityOffice
        fields = (
            "campus",
            "name",
            "code",
            "location_details",
            "operating_hours",
            "email",
            "phone",
            "office_notes",
            "is_active",
        )
        widgets = {"office_notes": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if isinstance(field.widget, forms.CheckboxInput):
                css = "form-check-input"
            elif isinstance(field.widget, forms.Select):
                css = "form-select"
            else:
                css = "form-control"
            field.widget.attrs.setdefault("class", css)


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ("name", "description", "icon_name", "sort_order", "is_active")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            css = "form-check-input" if isinstance(field.widget, forms.CheckboxInput) else "form-control"
            field.widget.attrs.setdefault("class", css)


class CampusLocationForm(forms.ModelForm):
    class Meta:
        model = CampusLocation
        fields = (
            "campus",
            "location_type",
            "zone_name",
            "building_name",
            "floor_label",
            "room_or_area",
            "description",
            "is_active",
        )
        widgets = {"description": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if isinstance(field.widget, forms.CheckboxInput):
                css = "form-check-input"
            elif isinstance(field.widget, forms.Select):
                css = "form-select"
            else:
                css = "form-control"
            field.widget.attrs.setdefault("class", css)
