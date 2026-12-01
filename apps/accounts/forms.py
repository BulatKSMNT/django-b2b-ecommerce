from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.conf import settings
from django.utils import timezone

from .models import Profile, User


class UserRegistrationForm(UserCreationForm):
    email = forms.EmailField(label="Email", required=True)
    first_name = forms.CharField(label="Имя", max_length=150, required=False)
    last_name = forms.CharField(label="Фамилия", max_length=150, required=False)
    agree_to_terms = forms.BooleanField(label="Согласие с политикой конфиденциальности и офертой", required=True)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email", "first_name", "last_name")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists() or User.objects.filter(username=email).exists():
            raise forms.ValidationError("Пользователь с таким email уже существует.")
        return email

    def clean_username(self):
        username = super().clean_username()
        if User.objects.filter(email__iexact=username).exists():
            raise forms.ValidationError("Этот логин уже используется.")
        return username

    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data["email"].strip().lower()
        user.terms_accepted_at = timezone.now()
        user.terms_version = settings.REGISTRATION_TERMS_VERSION

        if commit:
            user.save()
        return user


class ProfileForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = ("name", "profile_type")
        labels = {
            "name": "Название профиля",
            "profile_type": "Тип профиля",
        }
