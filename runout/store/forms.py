from django import forms
from django.contrib.auth.forms import AuthenticationForm, BaseUserCreationForm

from .cart import MAX_PER_ITEM
from .models import Order, User


class SearchForm(forms.Form):
    q = forms.CharField(required=False, max_length=100)
    genre = forms.CharField(required=False, max_length=50)


class QuantityForm(forms.Form):
    quantity = forms.IntegerField(min_value=0, max_value=MAX_PER_ITEM)


class RegisterForm(BaseUserCreationForm):
    class Meta:
        model = User
        fields = ["email"]

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()


class LoginForm(AuthenticationForm):
    error_messages = {
        "invalid_login": (
            "That email and password don't match an account. After several failed "
            "attempts, login is paused for 15 minutes."
        ),
        "inactive": "This account is inactive.",
    }


class ShippingForm(forms.ModelForm):
    class Meta:
        model = Order
        fields = [
            "ship_name",
            "ship_line1",
            "ship_line2",
            "ship_city",
            "ship_region",
            "ship_postcode",
        ]
        widgets = {
            "ship_name": forms.TextInput(attrs={"autocomplete": "name"}),
            "ship_line1": forms.TextInput(attrs={"autocomplete": "address-line1"}),
            "ship_line2": forms.TextInput(attrs={"autocomplete": "address-line2"}),
            "ship_city": forms.TextInput(attrs={"autocomplete": "address-level2"}),
            "ship_region": forms.TextInput(attrs={"autocomplete": "address-level1"}),
            "ship_postcode": forms.TextInput(attrs={"autocomplete": "postal-code"}),
        }


class PaymentForm(forms.Form):
    """Only the checkout id. The card inputs in the template have no name attribute,
    so browsers never send them and there is nothing here to receive them."""

    checkout_id = forms.UUIDField(widget=forms.HiddenInput)
