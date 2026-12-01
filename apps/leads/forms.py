from django import forms
import uuid
from phonenumber_field.formfields import PhoneNumberField

from .models import LEAD_COMMENT_MAX_LENGTH
from apps.shop.forms import MAX_CART_QUANTITY


class LeadForm(forms.Form):
    submission_id = forms.UUIDField(required=False, initial=uuid.uuid4, widget=forms.HiddenInput)
    fullname = forms.CharField(
        label="ФИО",
        max_length=255,
    )
    phone_number = PhoneNumberField(
        label="Телефон",
        region="RU",
    )
    email = forms.EmailField(
        label="Email",
    )
    comment = forms.CharField(
        label="Комментарий",
        required=False,
        max_length=LEAD_COMMENT_MAX_LENGTH,
        widget=forms.Textarea(attrs={"rows": 4}),
    )
    agree_to_policy = forms.BooleanField(
        label="Я согласен на обработку персональных данных",
        required=True,
    )


class ProductLeadForm(LeadForm):
    quantity = forms.IntegerField(min_value=1, max_value=MAX_CART_QUANTITY, required=False, initial=1)

    def clean_quantity(self):
        value = self.cleaned_data["quantity"]
        return 1 if value is None else value
