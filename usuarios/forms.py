from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError


class LoginForm(forms.Form):
    email = forms.EmailField(label='Correo empresarial', widget=forms.EmailInput(attrs={'class': 'input', 'autocomplete': 'username'}))
    password = forms.CharField(label='Contraseña', widget=forms.PasswordInput(attrs={'class': 'input', 'autocomplete': 'current-password'}))


class RecuperarForm(forms.Form):
    email = forms.EmailField(label='Correo empresarial', widget=forms.EmailInput(attrs={'class': 'input', 'autocomplete': 'email'}))


class RestablecerForm(forms.Form):
    password = forms.CharField(label='Nueva contraseña', min_length=10, widget=forms.PasswordInput(attrs={'class': 'input', 'autocomplete': 'new-password'}))
    confirmar = forms.CharField(label='Confirmar contraseña', widget=forms.PasswordInput(attrs={'class': 'input', 'autocomplete': 'new-password'}))

    def __init__(self, *args, **kwargs):
        self.usuario = kwargs.pop('usuario', None)
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get('password')
        confirmar = cleaned.get('confirmar')
        if password and confirmar and password != confirmar:
            self.add_error('confirmar', 'Las contraseñas no coinciden.')
        if password:
            try:
                validate_password(password, self.usuario)
            except ValidationError as error:
                self.add_error('password', error)
        return cleaned
