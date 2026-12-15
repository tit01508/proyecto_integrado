from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone


class ConfiguracionSeguridad(models.Model):
    """Parámetros administrables del límite de intentos de acceso."""
    max_intentos_admin = models.PositiveSmallIntegerField(default=3)
    bloqueo_admin_segundos = models.PositiveIntegerField(default=20)
    max_intentos_usuarios = models.PositiveSmallIntegerField(default=3)
    bloqueo_usuarios_segundos = models.PositiveIntegerField(default=20)
    max_intentos_ip = models.PositiveSmallIntegerField(default=60)
    ventana_ip_segundos = models.PositiveIntegerField(default=900)
    bloqueo_ip_segundos = models.PositiveIntegerField(default=900)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'configuración de seguridad'
        verbose_name_plural = 'configuración de seguridad'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)


class Perfil(models.Model):
    nombre = models.CharField(max_length=60)
    slug = models.CharField(max_length=60, unique=True)
    descripcion = models.TextField(blank=True)
    activo = models.BooleanField(default=True)

    def __str__(self):
        return self.nombre


class Receta(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    espesor = models.DecimalField(max_digits=8, decimal_places=3)
    material = models.CharField(max_length=100)
    limite_min = models.DecimalField(max_digits=8, decimal_places=3)
    limite_max = models.DecimalField(max_digits=8, decimal_places=3)
    activa = models.BooleanField(default=True)
    creada = models.DateTimeField(auto_now_add=True)

    def clean(self):
        if self.limite_min is not None and self.limite_max is not None and self.limite_min >= self.limite_max:
            raise ValidationError({'limite_max': 'El límite máximo debe ser mayor que el mínimo.'})
        errors = {}
        if self.limite_min is not None and not Decimal('0') <= self.limite_min <= Decimal('360'):
            errors['limite_min'] = 'El límite debe estar entre 0° y 360°.'
        if self.limite_max is not None and not Decimal('0') <= self.limite_max <= Decimal('360'):
            errors['limite_max'] = 'El límite debe estar entre 0° y 360°.'
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if self.activa:
            with transaction.atomic():
                type(self).objects.filter(activa=True).exclude(pk=self.pk).update(activa=False)
                return super().save(*args, **kwargs)
        return super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.nombre} · {self.material}'


class Lote(models.Model):
    ESTADOS = [('en_curso', 'En curso'), ('cerrado', 'Cerrado')]
    codigo = models.CharField(max_length=50, unique=True)
    receta = models.ForeignKey(Receta, on_delete=models.SET_NULL, null=True, blank=True, related_name='lotes')
    estado = models.CharField(max_length=12, choices=ESTADOS, default='en_curso')
    inicio = models.DateTimeField(auto_now_add=True)
    observacion = models.CharField(max_length=250, blank=True)

    def __str__(self):
        return self.codigo


class Batch(models.Model):
    lote = models.ForeignKey(Lote, on_delete=models.PROTECT, related_name='batches')
    numero = models.CharField(max_length=50)
    fecha_hora_trigger = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ['fecha_hora_trigger', 'numero']
        constraints = [
            models.UniqueConstraint(fields=['lote', 'numero'], name='unique_batch_numero_lote'),
        ]

    def __str__(self):
        return self.numero


class Inspeccion(models.Model):
    ESTADOS = [('aprobado', 'Aprobado'), ('rechazado', 'Rechazado'), ('sin_receta', 'Sin receta')]
    lote = models.ForeignKey(Lote, on_delete=models.PROTECT, related_name='inspecciones')
    receta = models.ForeignKey(Receta, on_delete=models.SET_NULL, null=True, blank=True, related_name='inspecciones')
    operador = models.ForeignKey('usuarios.Usuario', on_delete=models.SET_NULL, null=True, related_name='inspecciones')
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name='inspecciones')
    angulo = models.DecimalField(max_digits=8, decimal_places=3)
    limite_min = models.DecimalField(max_digits=8, decimal_places=3, null=True, blank=True)
    limite_max = models.DecimalField(max_digits=8, decimal_places=3, null=True, blank=True)
    estado = models.CharField(max_length=12, choices=ESTADOS)
    observacion = models.CharField(max_length=250, blank=True)
    fecha_hora = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ['-fecha_hora']
        indexes = [
            models.Index(fields=['lote', '-fecha_hora'], name='insp_lote_fecha_idx'),
        ]

    @property
    def turno_nombre(self):
        from .utils import turno_por_hora
        return turno_por_hora(self.fecha_hora)

    def __str__(self):
        return f'{self.lote.codigo} · {self.angulo}° · {self.get_estado_display()}'


class Evento(models.Model):
    lote = models.ForeignKey(Lote, on_delete=models.CASCADE, related_name='eventos')
    usuario = models.ForeignKey('usuarios.Usuario', on_delete=models.SET_NULL, null=True)
    descripcion = models.CharField(max_length=250)
    fecha_hora = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-fecha_hora']
        indexes = [
            models.Index(fields=['lote', 'fecha_hora'], name='evento_lote_fecha_idx'),
        ]


class Alarma(models.Model):
    ESTADOS = [('activa', 'Activa'), ('atendida', 'Atendida')]
    inspeccion = models.ForeignKey(Inspeccion, on_delete=models.CASCADE, related_name='alarmas')
    mensaje = models.CharField(max_length=250)
    estado = models.CharField(max_length=10, choices=ESTADOS, default='activa', db_index=True)
    fecha_hora = models.DateTimeField(auto_now_add=True, db_index=True)
    atendida_por = models.ForeignKey(
        'usuarios.Usuario', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='alarmas_atendidas',
    )
    fecha_atencion = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-fecha_hora']

    def __str__(self):
        return f'{self.inspeccion.lote.codigo} · {self.mensaje}'


class RegistroAuditoria(models.Model):
    usuario = models.ForeignKey(
        'usuarios.Usuario', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='acciones_auditadas',
    )
    entidad = models.CharField(max_length=60)
    objeto_id = models.CharField(max_length=40, blank=True)
    accion = models.CharField(max_length=40)
    valor_anterior = models.TextField(blank=True)
    valor_nuevo = models.TextField(blank=True)
    fecha_hora = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-fecha_hora']

    def __str__(self):
        return f'{self.entidad} · {self.accion} · {self.fecha_hora:%Y-%m-%d %H:%M}'
