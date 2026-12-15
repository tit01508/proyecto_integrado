import hashlib
import json
import logging
import math
import secrets
from datetime import timedelta
from functools import wraps
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.contrib.auth.hashers import make_password
from django.contrib.sessions.models import Session
from django.core.mail import send_mail
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.views.decorators.http import require_POST

from .forms import LoginForm, RecuperarForm, RestablecerForm
from .models import TokenRecuperacion, Usuario

logger = logging.getLogger(__name__)


def _verificar_turnstile(token, direccion_ip):
    secret = getattr(settings, 'TURNSTILE_SECRET_KEY', '')
    if not secret or not token:
        return False
    payload = {'secret': secret, 'response': token}
    if direccion_ip:
        payload['remoteip'] = direccion_ip
    solicitud = Request(
        'https://challenges.cloudflare.com/turnstile/v0/siteverify',
        data=urlencode(payload).encode('utf-8'),
        headers={'Content-Type': 'application/x-www-form-urlencoded'},
        method='POST',
    )
    try:
        with urlopen(solicitud, timeout=5) as respuesta:
            resultado = json.loads(respuesta.read().decode('utf-8'))
        return resultado.get('success') is True
    except Exception:
        logger.exception('No se pudo validar el desafío de seguridad de Turnstile')
        return False


def _limite_ip_login(request):
    from contenido.models import ConfiguracionSeguridad

    configuracion = ConfiguracionSeguridad.objects.filter(pk=1).first()
    max_intentos = configuracion.max_intentos_ip if configuracion else 60
    ventana = configuracion.ventana_ip_segundos if configuracion else 900
    duracion_bloqueo = configuracion.bloqueo_ip_segundos if configuracion else 900
    forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR', '')
    ip = forwarded_for.split(',')[-1].strip() if forwarded_for else request.META.get('REMOTE_ADDR', 'desconocida')
    digest_ip = hashlib.sha256(ip.encode('utf-8')).hexdigest()
    clave_ventana = f'login:ip:intentos:{digest_ip}'
    clave_bloqueo = f'login:ip:bloqueo:{digest_ip}'
    ahora = timezone.now().timestamp()
    bloqueado_hasta = cache.get(clave_bloqueo)
    if bloqueado_hasta and bloqueado_hasta > ahora:
        segundos = max(1, math.ceil(bloqueado_hasta - ahora))
        return f'Demasiados intentos desde esta conexión. Espera {segundos} segundos antes de volver a intentarlo.'
    if request.method == 'POST':
        if cache.add(clave_ventana, 1, timeout=ventana):
            intentos = 1
        else:
            try:
                intentos = cache.incr(clave_ventana)
            except ValueError:
                cache.add(clave_ventana, 1, timeout=ventana)
                intentos = 1
        if intentos > max_intentos:
            hasta = ahora + duracion_bloqueo
            cache.set(clave_bloqueo, hasta, timeout=duracion_bloqueo)
            return f'Demasiados intentos desde esta conexión. Espera {duracion_bloqueo} segundos antes de volver a intentarlo.'
    return None


def login_view(request):
    admin_id = request.session.get('admin_id')
    usuario_id = request.session.get('usuario_id')
    usuario_sesion = Usuario.objects.select_related('perfil').filter(
        pk=admin_id or usuario_id, activo=True
    ).first() if (admin_id or usuario_id) else None
    if usuario_sesion:
        return redirect('dashboard')
    request.session.pop('admin_id', None)
    request.session.pop('usuario_id', None)

    form = LoginForm(request.POST or None)
    error = None
    turnstile_enabled = bool(
        getattr(settings, 'TURNSTILE_SITE_KEY', '')
        and getattr(settings, 'TURNSTILE_SECRET_KEY', '')
    )
    turnstile_required = turnstile_enabled and bool(
        request.session.get('login_turnstile_required')
    )

    def render_login(error_message=None):
        return render(request, 'usuarios/login.html', {
            'form': form,
            'error': error_message,
            'turnstile_enabled': turnstile_enabled,
            'turnstile_required': turnstile_required,
            'turnstile_site_key': getattr(settings, 'TURNSTILE_SITE_KEY', ''),
        })

    error_ip = _limite_ip_login(request)
    if error_ip:
        return render_login(error_ip)
    if request.method == 'POST' and form.is_valid():
        if turnstile_required:
            forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR', '')
            direccion_ip = forwarded_for.split(',')[-1].strip() if forwarded_for else request.META.get('REMOTE_ADDR', '')
            token_turnstile = request.POST.get('cf-turnstile-response', '')
            if not _verificar_turnstile(token_turnstile, direccion_ip):
                return render_login('Completa la verificación de seguridad para continuar.')
        usuario = Usuario.objects.select_related('perfil').filter(
            email__iexact=form.cleaned_data['email']
        ).first()
        ahora = timezone.now()
        bloqueado = usuario and usuario.bloqueado_hasta and usuario.bloqueado_hasta > ahora
        mensaje_bloqueo = None
        if bloqueado:
            segundos_restantes = max(1, math.ceil((usuario.bloqueado_hasta - ahora).total_seconds()))
            mensaje_bloqueo = f'La cuenta está bloqueada por intentos fallidos. Intenta nuevamente en {segundos_restantes} segundos.'
        if usuario and not bloqueado and usuario.check_password(form.cleaned_data['password']) and usuario.activo and usuario.perfil_id and not usuario.requiere_definir_password:
            usuario.intentos_fallidos = 0
            usuario.bloqueado_hasta = None
            usuario.save(update_fields=['intentos_fallidos', 'bloqueado_hasta'])
            forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR', '')
            ip = forwarded_for.split(',')[-1].strip() if forwarded_for else request.META.get('REMOTE_ADDR', 'desconocida')
            cache.delete('login:ip:intentos:' + hashlib.sha256(ip.encode('utf-8')).hexdigest())
            request.session.pop('login_turnstile_required', None)
            request.session.cycle_key()
            if usuario.es_admin:
                request.session['admin_id'] = usuario.id
                return redirect('dashboard')
            request.session['usuario_id'] = usuario.id
            return redirect('dashboard')
        if usuario and not bloqueado:
            usuario.intentos_fallidos += 1
            campos = ['intentos_fallidos']
            from contenido.models import ConfiguracionSeguridad
            configuracion = ConfiguracionSeguridad.objects.filter(pk=1).first()
            if configuracion is None:
                max_intentos, duracion_bloqueo = 3, 20
            elif usuario.es_admin:
                max_intentos = configuracion.max_intentos_admin
                duracion_bloqueo = configuracion.bloqueo_admin_segundos
            else:
                max_intentos = configuracion.max_intentos_usuarios
                duracion_bloqueo = configuracion.bloqueo_usuarios_segundos
            if usuario.intentos_fallidos >= max_intentos:
                usuario.intentos_fallidos = 0
                usuario.bloqueado_hasta = ahora + timedelta(seconds=duracion_bloqueo)
                campos.append('bloqueado_hasta')
                mensaje_bloqueo = f'Se alcanzó el máximo de {max_intentos} intentos. La cuenta está bloqueada por {duracion_bloqueo} segundos.'
                destinatario_alertas = settings.CORREOS_RECUPERACION.get('admin@aza.cl')
                if destinatario_alertas:
                    forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR', '')
                    direccion_ip = forwarded_for.split(',')[-1].strip() if forwarded_for else request.META.get('REMOTE_ADDR', 'desconocida')
                    try:
                        send_mail(
                            'Alerta de seguridad · Aceros AZA',
                            (
                                'Se bloqueó una cuenta por intentos fallidos de inicio de sesión.\n\n'
                                f'Cuenta: {usuario.email}\n'
                                f'Nombre: {usuario.nombre}\n'
                                f'Fecha y hora: {timezone.localtime(ahora).strftime("%d/%m/%Y %H:%M:%S")}\n'
                                f'Duración del bloqueo: {duracion_bloqueo} segundos\n'
                                f'Dirección IP reportada: {direccion_ip}\n\n'
                                'Si no reconoces estos intentos, revisa la seguridad de la cuenta.'
                            ),
                            settings.DEFAULT_FROM_EMAIL,
                            [destinatario_alertas],
                            fail_silently=False,
                        )
                    except Exception:
                        logger.exception('No se pudo enviar el aviso por bloqueo de inicio de sesión para la cuenta %s', usuario.pk)
            usuario.save(update_fields=campos)
        if usuario:
            from contenido.models import RegistroAuditoria
            RegistroAuditoria.objects.create(
                usuario=usuario, entidad='sesion', objeto_id=str(usuario.pk),
                accion='inicio_fallido', valor_nuevo='Credenciales inválidas o cuenta temporalmente bloqueada.',
            )
        error = mensaje_bloqueo or 'Credenciales inválidas.'
        if turnstile_enabled:
            request.session['login_turnstile_required'] = True
            turnstile_required = True

    return render_login(error)


@require_POST
def logout_view(request):
    request.session.flush()
    return redirect('login')


def emitir_token_recuperacion(usuario, request):
    TokenRecuperacion.objects.filter(usuario=usuario, usado=False).update(usado=True)
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode('utf-8')).hexdigest()
    TokenRecuperacion.objects.create(
        usuario=usuario,
        token_hash=token_hash,
        fecha_expiracion=timezone.now() + timedelta(minutes=30),
    )
    uid = urlsafe_base64_encode(force_bytes(usuario.pk))
    url = request.build_absolute_uri(reverse('restablecer', kwargs={'uidb64': uid, 'token': token}))
    send_mail(
        'Acceso a Aceros AZA',
        f'Usa este enlace para definir o restablecer tu contraseña. Vence en 30 minutos y sirve una sola vez:\n\n{url}',
        settings.DEFAULT_FROM_EMAIL,
        [settings.CORREOS_RECUPERACION.get(usuario.email, usuario.email)],
        fail_silently=False,
    )


def recuperar_password(request):
    form = RecuperarForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        correo = form.cleaned_data['email'].strip().casefold()
        clave_limite = 'recuperacion:email:' + hashlib.sha256(correo.encode('utf-8')).hexdigest()
        if cache.add(clave_limite, 1, timeout=15 * 60):
            solicitudes = 1
        else:
            try:
                solicitudes = cache.incr(clave_limite)
            except ValueError:
                cache.add(clave_limite, 1, timeout=15 * 60)
                solicitudes = 1

        if solicitudes > 3:
            messages.warning(request, 'Has alcanzado el máximo de 3 solicitudes. Espera a que finalice el período de 15 minutos antes de intentarlo nuevamente.')
            return redirect('recuperar')

        usuario = Usuario.objects.filter(email__iexact=correo, activo=True).first()
        if usuario:
            try:
                emitir_token_recuperacion(usuario, request)
            except Exception:
                logger.exception('No se pudo enviar el enlace de recuperación de cuenta %s', usuario.pk)
        messages.info(request, 'Si el correo está registrado, te enviamos un enlace para restablecer la contraseña.')
        return redirect('recuperar')
    return render(request, 'usuarios/recuperacion.html', {'form': form, 'modo': 'solicitar'})


def restablecer_password(request, uidb64, token):
    usuario = None
    registro = None
    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
        usuario = Usuario.objects.filter(pk=uid, activo=True).first()
        digest = hashlib.sha256(token.encode('utf-8')).hexdigest()
        if usuario:
            registro = TokenRecuperacion.objects.filter(
                usuario=usuario, token_hash=digest, usado=False,
                fecha_expiracion__gt=timezone.now(),
            ).first()
    except (ValueError, TypeError, OverflowError, UnicodeDecodeError):
        usuario = None
    if usuario is None or registro is None:
        return render(request, 'usuarios/recuperacion.html', {'modo': 'invalido'})
    form = RestablecerForm(request.POST or None, usuario=usuario)
    if request.method == 'POST' and form.is_valid():
        usuario.set_password(form.cleaned_data['password'])
        usuario.intentos_fallidos = 0
        usuario.bloqueado_hasta = None
        usuario.requiere_definir_password = False
        usuario.save(update_fields=['password', 'intentos_fallidos', 'bloqueado_hasta', 'requiere_definir_password'])
        TokenRecuperacion.objects.filter(usuario=usuario, usado=False).update(usado=True)
        for sesion in Session.objects.all().iterator():
            try:
                datos = sesion.get_decoded()
            except Exception:
                continue
            if datos.get('admin_id') == usuario.pk or datos.get('usuario_id') == usuario.pk:
                sesion.delete()
        messages.success(request, 'Contraseña actualizada. Ya puedes iniciar sesión.')
        return redirect('login')
    return render(request, 'usuarios/recuperacion.html', {'form': form, 'modo': 'restablecer'})


def admin_required(view_func):
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        session_id = request.session.get('admin_id') or request.session.get('usuario_id')
        usuario = Usuario.objects.select_related('perfil').filter(
            pk=session_id, activo=True
        ).first() if session_id else None
        if usuario is None:
            request.session.pop('admin_id', None)
            request.session.pop('usuario_id', None)
            return redirect('login')
        if not usuario.es_admin:
            return HttpResponseForbidden('No tienes permiso para acceder a esta sección.')
        request.admin = usuario
        request.usuario = usuario
        request.es_admin = usuario.es_admin
        request.es_supervisor = False
        request.es_operador = False
        return view_func(request, *args, **kwargs)
    return wrapped


def supervisor_required(view_func):
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        session_id = request.session.get('admin_id') or request.session.get('usuario_id')
        usuario = Usuario.objects.select_related('perfil').filter(
            pk=session_id, activo=True
        ).first() if session_id else None
        if usuario is None:
            request.session.pop('admin_id', None)
            request.session.pop('usuario_id', None)
            return redirect('login')
        perfil = usuario.perfil.slug if usuario.perfil_id else ''
        if perfil not in ('supervisor', 'administrador'):
            return HttpResponseForbidden('No tienes permiso para acceder a esta sección.')
        request.usuario = usuario
        request.admin = usuario if usuario.es_admin else None
        request.es_admin = usuario.es_admin
        request.es_supervisor = perfil == 'supervisor'
        request.es_operador = False
        return view_func(request, *args, **kwargs)
    return wrapped


def usuario_required(view_func):
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        session_id = request.session.get('admin_id') or request.session.get('usuario_id')
        usuario = Usuario.objects.select_related('perfil').filter(
            pk=session_id, activo=True
        ).first() if session_id else None
        if usuario is None:
            request.session.pop('admin_id', None)
            request.session.pop('usuario_id', None)
            return redirect('login')
        if not usuario.perfil_id or usuario.perfil.slug not in ('operador', 'supervisor', 'administrador'):
            return HttpResponseForbidden('Tu cuenta no tiene un rol habilitado.')
        request.usuario = usuario
        perfil = usuario.perfil.slug
        request.es_admin = perfil == 'administrador'
        request.es_supervisor = perfil == 'supervisor'
        request.es_operador = perfil == 'operador'
        return view_func(request, *args, **kwargs)
    return wrapped
