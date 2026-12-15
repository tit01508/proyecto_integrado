from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from uuid import uuid4
from .models import ConfiguracionSeguridad, Inspeccion, Lote, Receta
from .models import Perfil
from .utils import prefijo_receta

class StyleForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'input'

class RecetaForm(StyleForm):
    class Meta:
        model = Receta
        fields = ['nombre', 'espesor', 'material', 'limite_min', 'limite_max', 'activa']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.fields['activa'].initial = False

class LoteForm(StyleForm):
    class Meta:
        model = Lote
        fields = ['receta', 'estado', 'observacion']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['codigo'] = forms.CharField(
            label='Código de lote', required=False, disabled=True,
            initial=self.instance.codigo if self.instance.pk else 'Se genera al guardar',
            help_text='Formato automático: receta-año-mes-día-id.',
        )
        recetas_disponibles = Receta.objects.filter(activa=True)
        # Al editar, mantener disponible la receta actual aunque haya sido
        # desactivada después de asignarla al lote.
        if self.instance.pk and self.instance.receta_id:
            recetas_disponibles = (Receta.objects.filter(pk=self.instance.receta_id) |
                                   recetas_disponibles)
        self.fields['receta'].queryset = recetas_disponibles.distinct()
        self.fields['receta'].required = True

    def save(self, commit=True):
        lote = super().save(commit=False)
        if not commit:
            return lote
        with transaction.atomic():
            if lote.pk is None:
                lote.codigo = f'pendiente-{uuid4().hex}'
                lote.save()
                fecha = timezone.localtime(lote.inicio).date()
                prefijo = prefijo_receta(lote.receta)
                lote.codigo = f'{prefijo}-{fecha.year}-{fecha.month}-{fecha.day}-{lote.pk}'
                lote.save(update_fields=['codigo'])
            else:
                lote.save()
            self.save_m2m()
        return lote

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('estado') == 'en_curso':
            abiertos = Lote.objects.filter(estado='en_curso')
            if self.instance.pk:
                abiertos = abiertos.exclude(pk=self.instance.pk)
            if abiertos.exists():
                raise forms.ValidationError('Ya existe un lote en curso. Cierra el lote activo antes de iniciar otro.')
        return cleaned

class InspeccionForm(forms.Form):
    lote = forms.ModelChoiceField(queryset=Lote.objects.none(), label='Lote en curso')
    receta_activa = forms.CharField(label='Receta activa', required=False, disabled=True)
    tolerancia = forms.CharField(label='Tolerancia', required=False, disabled=True)
    batch = forms.CharField(max_length=50, required=False, label='Número de batch')
    angulo = forms.DecimalField(max_digits=8, decimal_places=3, label='Ángulo medido')
    estado = forms.ChoiceField(
        label='Estado de la inspección',
        choices=[('', 'Selecciona el resultado'), ('aprobado', 'Aprobado'), ('rechazado', 'Rechazado')],
    )
    observacion = forms.CharField(max_length=250, required=False, label='Observación', widget=forms.Textarea(attrs={'rows': 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        lotes = Lote.objects.filter(estado='en_curso').select_related('receta').order_by('-inicio')
        self.fields['lote'].queryset = lotes
        if not self.is_bound:
            lote_inicial = lotes.first()
            if lote_inicial:
                self.initial.setdefault('lote', lote_inicial.pk)
                lote_seleccionado = lote_inicial
        else:
            lote_id = self.data.get(self.add_prefix('lote'))
            lote_seleccionado = lotes.filter(pk=lote_id).first() if lote_id else None

        receta = None
        if lote_seleccionado and lote_seleccionado.receta_id and lote_seleccionado.receta.activa:
            receta = lote_seleccionado.receta
        if receta is None:
            receta = Receta.objects.filter(activa=True).order_by('nombre').first()
        self.fields['receta_activa'].initial = receta.nombre if receta else 'No hay receta activa'
        self.fields['tolerancia'].initial = (
            f'{receta.limite_min}° — {receta.limite_max}°' if receta else '—'
        )
        for field in self.fields.values():
            field.widget.attrs['class'] = 'input'

    def clean_angulo(self):
        angulo = self.cleaned_data['angulo']
        if not 0 <= angulo <= 360:
            raise forms.ValidationError('El ángulo debe estar entre 0° y 360°.')
        return angulo


class InspeccionEstadoForm(forms.Form):
    estado = forms.ChoiceField(label='Estado de la inspección', choices=Inspeccion.ESTADOS)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'input'


class ConfiguracionSeguridadForm(StyleForm):
    class Meta:
        model = ConfiguracionSeguridad
        fields = ('max_intentos_admin', 'bloqueo_admin_segundos', 'max_intentos_usuarios', 'bloqueo_usuarios_segundos', 'max_intentos_ip', 'ventana_ip_segundos', 'bloqueo_ip_segundos')
        labels = {
            'max_intentos_admin': 'Intentos fallidos del administrador',
            'bloqueo_admin_segundos': 'Bloqueo del administrador (segundos)',
            'max_intentos_usuarios': 'Intentos fallidos de operadores y supervisores',
            'bloqueo_usuarios_segundos': 'Bloqueo de operadores y supervisores (segundos)',
            'max_intentos_ip': 'Solicitudes de inicio de sesión por IP',
            'ventana_ip_segundos': 'Ventana de conteo por IP (segundos)',
            'bloqueo_ip_segundos': 'Bloqueo temporal por IP (segundos)',
        }
        help_texts = {
            'max_intentos_admin': 'Cantidad de intentos antes del bloqueo.',
            'bloqueo_admin_segundos': 'Duración del bloqueo. Ejemplo: 20 segundos para una demostración.',
            'max_intentos_usuarios': 'Cantidad de intentos antes del bloqueo.',
            'bloqueo_usuarios_segundos': 'Duración del bloqueo en segundos.',
            'max_intentos_ip': 'Límite adicional para frenar intentos automatizados. No requiere CAPTCHA.',
            'ventana_ip_segundos': 'Período en que se cuentan las solicitudes.',
            'bloqueo_ip_segundos': 'Duración del bloqueo de nuevas solicitudes desde esa dirección.',
        }
        widgets = {
            'max_intentos_admin': forms.NumberInput(attrs={'min': 1, 'max': 20}),
            'bloqueo_admin_segundos': forms.NumberInput(attrs={'min': 1, 'max': 86400}),
            'max_intentos_usuarios': forms.NumberInput(attrs={'min': 1, 'max': 20}),
            'bloqueo_usuarios_segundos': forms.NumberInput(attrs={'min': 1, 'max': 86400}),
            'max_intentos_ip': forms.NumberInput(attrs={'min': 1, 'max': 500}),
            'ventana_ip_segundos': forms.NumberInput(attrs={'min': 1, 'max': 86400}),
            'bloqueo_ip_segundos': forms.NumberInput(attrs={'min': 1, 'max': 86400}),
        }

    def clean(self):
        data = super().clean()
        for field in ('max_intentos_admin', 'max_intentos_usuarios'):
            value = data.get(field)
            if value is not None and not 1 <= value <= 20:
                self.add_error(field, 'El valor debe estar entre 1 y 20.')
        for field in ('bloqueo_admin_segundos', 'bloqueo_usuarios_segundos'):
            value = data.get(field)
            if value is not None and not 1 <= value <= 86400:
                self.add_error(field, 'El valor debe estar entre 1 segundo y 24 horas.')
        value = data.get('max_intentos_ip')
        if value is not None and not 1 <= value <= 500:
            self.add_error('max_intentos_ip', 'El valor debe estar entre 1 y 500 solicitudes.')
        for field in ('ventana_ip_segundos', 'bloqueo_ip_segundos'):
            value = data.get(field)
            if value is not None and not 1 <= value <= 86400:
                self.add_error(field, 'El valor debe estar entre 1 segundo y 24 horas.')
        return data

class UsuarioForm(forms.Form):
    nombre = forms.CharField(label='Nombre', max_length=150, widget=forms.TextInput(attrs={'class':'input'}))
    email = forms.EmailField(label='Correo empresarial', widget=forms.EmailInput(attrs={'class':'input'}))
    perfil = forms.ModelChoiceField(label='Rol', queryset=Perfil.objects.none(), widget=forms.Select(attrs={'class':'input'}))
    activo = forms.BooleanField(label='Cuenta activa', required=False, initial=True)
    def __init__(self, *args, **kwargs):
        self.usuario_id = kwargs.pop('usuario_id', None)
        super().__init__(*args, **kwargs)
        self.fields['perfil'].queryset = Perfil.objects.filter(activo=True)
        creando_usuario = self.usuario_id is None
        self.fields['password'] = forms.CharField(
                label='Contraseña' if creando_usuario else 'Nueva contraseña (opcional)',
                required=creando_usuario, min_length=10,
                widget=forms.PasswordInput(attrs={
                    'class': 'input',
                    'autocomplete': 'new-password',
                    'placeholder': 'Mínimo 10 caracteres' if creando_usuario else 'Deja en blanco para mantener la actual',
                }),
                help_text='Se guardará protegida y no se podrá consultar después.' if creando_usuario else 'Completa este campo solo si necesitas cambiarla.',
        )
        self.fields['confirmar_password'] = forms.CharField(
                label='Confirmar contraseña' if creando_usuario else 'Confirmar nueva contraseña',
                required=creando_usuario,
                widget=forms.PasswordInput(attrs={
                    'class': 'input',
                    'autocomplete': 'new-password',
                }),
        )

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get('password')
        confirmar = cleaned.get('confirmar_password')
        if (password or confirmar) and password != confirmar:
            self.add_error('confirmar_password', 'Las contraseñas no coinciden.')
        if password:
            try:
                validate_password(password)
            except ValidationError as error:
                self.add_error('password', error)
        return cleaned

    def clean_email(self):
        from usuarios.models import Usuario
        email = self.cleaned_data['email']
        existentes = Usuario.objects.filter(email__iexact=email)
        if self.usuario_id:
            existentes = existentes.exclude(pk=self.usuario_id)
        if existentes.exists():
            raise forms.ValidationError('Ya existe una cuenta con este correo.')
        return email
