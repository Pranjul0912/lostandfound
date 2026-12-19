from django import forms
from apps.audit.models import DisputeReport
from apps.categories.models import Category
from apps.locations.models import CampusLocation
from .models import FoundReport, LostReport


class LostReportForm(forms.ModelForm):
    class Meta:
        model = LostReport
        fields = (
            "title",
            "category",
            "description",
            "image",
            "lost_date",
            "lost_time_approx",
            "location",
            "building",
            "floor",
            "specific_location",
            "color",
            "brand",
            "identifying_features",
            "additional_info",
            "contact_preference",
        )
        widgets = {
            "lost_date": forms.DateInput(attrs={"type": "date"}),
            "lost_time_approx": forms.TimeInput(attrs={"type": "time"}),
            "description": forms.Textarea(attrs={"rows": 3}),
            "identifying_features": forms.Textarea(attrs={"rows": 2}),
            "additional_info": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, campus=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.filter(is_active=True)
        if campus:
            self.fields["location"].queryset = CampusLocation.objects.filter(
                campus=campus, is_active=True
            ).order_by("location_type", "building_name", "floor_label", "room_or_area")
        else:
            self.fields["location"].queryset = CampusLocation.objects.none()

        self.fields["title"].widget.attrs.setdefault("placeholder", "e.g., Charcoal MacBook Charger, Teal Water Bottle")
        self.fields["description"].widget.attrs.setdefault("placeholder", "Describe size, visible details, and what was inside or attached...")
        self.fields["color"].widget.attrs.setdefault("placeholder", "e.g., Black, Navy, Silver")
        self.fields["brand"].widget.attrs.setdefault("placeholder", "e.g., Apple, Dell, Wildcraft")
        self.fields["identifying_features"].widget.attrs.setdefault("placeholder", "Stickers, scratches, engraving, or unique markings")
        self.fields["additional_info"].widget.attrs.setdefault("placeholder", "Any extra context for campus staff")

        self.fields["image"].widget.attrs.setdefault("accept", "image/jpeg,image/png,image/webp")
        self.fields["image"].widget.attrs.setdefault("data-preview-target", "lostImagePreview")

        self.fields["location"].required = False
        self.fields["location"].label = "Campus Area / Directory Location"
        self.fields["location"].empty_label = "Select a campus area (optional)"
        self.fields["location"].help_text = "Auto-fills building, floor, and room below."
        self.fields["building"].label = "Building / Campus Zone"
        self.fields["building"].widget.attrs.setdefault("placeholder", "e.g., Academic Block A, Central Library")
        self.fields["floor"].label = "Floor (Optional)"
        self.fields["floor"].widget.attrs.setdefault("placeholder", "e.g., 2nd Floor")
        self.fields["specific_location"].label = "Room / Specific Spot"
        self.fields["specific_location"].widget.attrs.setdefault("placeholder", "e.g., Reading Hall Desk 12, Cafeteria Table")

        for name, field in self.fields.items():
            css = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            field.widget.attrs.setdefault("class", css)

    def is_valid(self):
        valid = super().is_valid()
        if not valid:
            for name in self.errors:
                if name in self.fields:
                    existing = self.fields[name].widget.attrs.get("class", "")
                    if "is-invalid" not in existing.split():
                        self.fields[name].widget.attrs["class"] = f"{existing} is-invalid".strip()
        return valid


class FoundReportForm(forms.ModelForm):
    class Meta:
        model = FoundReport
        fields = (
            "title",
            "category",
            "description",
            "image",
            "secondary_image",
            "found_date",
            "found_time_approx",
            "location",
            "building",
            "floor",
            "specific_location",
            "color",
            "brand",
            "identifying_features",
            "current_storage_location",
            "contact_privacy",
        )
        widgets = {
            "found_date": forms.DateInput(attrs={"type": "date"}),
            "found_time_approx": forms.TimeInput(attrs={"type": "time"}),
            "description": forms.Textarea(attrs={"rows": 3}),
            "identifying_features": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, campus=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.filter(is_active=True)
        if campus:
            self.fields["location"].queryset = CampusLocation.objects.filter(
                campus=campus, is_active=True
            ).order_by("location_type", "building_name", "floor_label", "room_or_area")
        else:
            self.fields["location"].queryset = CampusLocation.objects.none()

        self.fields["title"].widget.attrs.setdefault("placeholder", "e.g., Navy Cardholder, Silver Locker Key Ring")
        self.fields["description"].widget.attrs.setdefault("placeholder", "Summarize visible appearance without exposing private verification details...")
        self.fields["color"].widget.attrs.setdefault("placeholder", "e.g., Charcoal, Teal")
        self.fields["brand"].widget.attrs.setdefault("placeholder", "e.g., Apple, Fossil, Milton")
        self.fields["identifying_features"].widget.attrs.setdefault("placeholder", "Visible mark or note; hold back one detail to verify ownership")

        self.fields["image"].widget.attrs.setdefault("accept", "image/jpeg,image/png,image/webp")
        self.fields["image"].widget.attrs.setdefault("data-preview-target", "foundImagePreview")
        self.fields["secondary_image"].label = "Additional Photo (Optional)"
        self.fields["secondary_image"].widget.attrs.setdefault("accept", "image/jpeg,image/png,image/webp")
        self.fields["secondary_image"].widget.attrs.setdefault("data-preview-target", "foundSecondaryImagePreview")

        self.fields["location"].required = False
        self.fields["location"].label = "Campus Area / Directory Location"
        self.fields["location"].empty_label = "Select a campus area (optional)"
        self.fields["building"].label = "Building / Campus Zone"
        self.fields["building"].widget.attrs.setdefault("placeholder", "e.g., Central Library, Tech Cafeteria")
        self.fields["floor"].label = "Floor (Optional)"
        self.fields["specific_location"].label = "Room / Specific Spot Found"
        self.fields["specific_location"].widget.attrs.setdefault("placeholder", "e.g., Reading Atrium Desk 4")
        self.fields["current_storage_location"].label = "Current Custody / Office Desk"
        self.fields["current_storage_location"].widget.attrs.setdefault("placeholder", "e.g., Central Library AO Desk or Held by Finder")

        for name, field in self.fields.items():
            css = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            field.widget.attrs.setdefault("class", css)

    def is_valid(self):
        valid = super().is_valid()
        if not valid:
            for name in self.errors:
                if name in self.fields:
                    existing = self.fields[name].widget.attrs.get("class", "")
                    if "is-invalid" not in existing.split():
                        self.fields[name].widget.attrs["class"] = f"{existing} is-invalid".strip()
        return valid


class DisputeReportForm(forms.ModelForm):
    class Meta:
        model = DisputeReport
        fields = ("target_type", "target_id", "reason", "details")
        widgets = {
            "details": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            css = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            field.widget.attrs.setdefault("class", css)
