from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password

from .models import ResellerLead

User = get_user_model()


class SignupForm(forms.Form):
    """Conta do comprador: o e-mail é o próprio login."""
    name = forms.CharField(label="Seu nome", max_length=120)
    email = forms.EmailField(label="E-mail", max_length=150)
    password = forms.CharField(label="Senha", widget=forms.PasswordInput)
    password_again = forms.CharField(label="Repita a senha", widget=forms.PasswordInput)
    accept = forms.BooleanField(label="Li e aceito os termos de uso e a política de privacidade")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(username__iexact=email).exists() or User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Já existe uma conta com esse e-mail. Use \"Entrar\".")
        return email

    def clean(self):
        data = super().clean()
        password = data.get("password")
        if password and password != data.get("password_again"):
            self.add_error("password_again", "As senhas não são iguais.")
        elif password:
            try:
                validate_password(password, User(username=data.get("email", ""), email=data.get("email", "")))
            except forms.ValidationError as e:
                self.add_error("password", e)
        return data

    def save(self):
        data = self.cleaned_data
        first, _, last = data["name"].strip().partition(" ")
        return User.objects.create_user(
            username=data["email"], email=data["email"], password=data["password"],
            first_name=first[:150], last_name=last[:150])


class ResellerLeadForm(forms.ModelForm):
    # campo isca: pessoas não veem; robôs preenchem
    website = forms.CharField(required=False, widget=forms.TextInput(attrs={"tabindex": "-1", "autocomplete": "off"}))

    class Meta:
        model = ResellerLead
        fields = ["name", "company", "email", "phone", "city", "message"]
        widgets = {"message": forms.Textarea(attrs={"rows": 4})}
