from django import forms

# Keeps quantities well inside PositiveIntegerField range and sane for a B2B request.
MAX_CART_QUANTITY = 10_000


class AddToCartForm(forms.Form):
    quantity = forms.IntegerField(min_value=1, max_value=MAX_CART_QUANTITY, initial=1, label="Количество")
    next = forms.CharField(required=False, widget=forms.HiddenInput)


class UpdateCartItemForm(forms.Form):
    quantity = forms.IntegerField(min_value=0, max_value=MAX_CART_QUANTITY, initial=1, label="Количество")
    next = forms.CharField(required=False, widget=forms.HiddenInput)
