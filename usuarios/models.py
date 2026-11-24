from django.contrib.auth.hashers import check_password, make_password
from django.db import models
from django.utils import timezone

ADMIN_SLUG = 'administrador'


class Usuario(models.Model):
    nombre = models.CharField(max_length=150)
    email = models.EmailField(unique=True)
    password = models.CharField(max_length=128)
    perfil = models.ForeignKey(
        'contenido.Perfil', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='usuarios',
    )
    fecha_registro = models.DateTimeField(auto_now_add=True)
    activo = models.BooleanField(default=True)
    intentos_fallidos = models.PositiveSmallIntegerField(default=0)
    bloqueado_hasta = models.DateTimeField(null=True, blank=True)
    requiere_definir_password = models.BooleanField(default=False)

    class Meta:
        ordering = ['id']

    def set_password(self, raw_password):
        self.password = make_password(raw_password)

    def check_password(self, raw_password):
        return check_password(raw_password, self.password)

    @property
    def es_admin(self):
        return bool(self.perfil_id and self.perfil.slug == ADMIN_SLUG)

    def __str__(self):
        return self.email


class TokenRecuperacion(models.Model):
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE, related_name='tokens_recuperacion')
    token_hash = models.CharField(max_length=64, unique=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_expiracion = models.DateTimeField()
    usado = models.BooleanField(default=False)

    class Meta:
        ordering = ['-fecha_creacion']

    @property
    def vigente(self):
        return not self.usado and self.fecha_expiracion > timezone.now()
