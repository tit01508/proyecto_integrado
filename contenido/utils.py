from datetime import datetime, time, timedelta

from django.conf import settings
from django.utils import timezone
from django.utils.text import slugify


def turno_actual(ahora=None):
    """Devuelve el turno configurado y el inicio de su ventana local."""
    ahora = timezone.localtime(ahora or timezone.now())
    hora = ahora.time().replace(tzinfo=None)
    for turno in settings.AZA_TURNOS:
        inicio = time.fromisoformat(turno['inicio'])
        fin = time.fromisoformat(turno['fin'])
        cruza_medianoche = inicio >= fin
        en_turno = (hora >= inicio or hora < fin) if cruza_medianoche else inicio <= hora < fin
        if not en_turno:
            continue
        fecha_inicio = ahora.date()
        if cruza_medianoche and hora < fin:
            fecha_inicio -= timedelta(days=1)
        inicio_naive = datetime.combine(fecha_inicio, inicio)
        inicio_aware = timezone.make_aware(inicio_naive, timezone.get_current_timezone())
        return turno, inicio_aware
    raise ValueError('La configuración AZA_TURNOS debe cubrir todas las horas del día.')


def intervalo_turno(turno, fecha):
    inicio = time.fromisoformat(turno['inicio'])
    fin = time.fromisoformat(turno['fin'])
    desde = timezone.make_aware(datetime.combine(fecha, inicio), timezone.get_current_timezone())
    hasta_fecha = fecha + timedelta(days=1) if inicio >= fin else fecha
    hasta = timezone.make_aware(datetime.combine(hasta_fecha, fin), timezone.get_current_timezone())
    return desde, hasta


def turno_por_hora(fecha_hora):
    """Devuelve el nombre del turno que estaba activo al ocurrir un evento."""
    hora = timezone.localtime(fecha_hora).time().replace(tzinfo=None)
    for turno in settings.AZA_TURNOS:
        inicio = time.fromisoformat(turno['inicio'])
        fin = time.fromisoformat(turno['fin'])
        en_turno = (hora >= inicio or hora < fin) if inicio >= fin else inicio <= hora < fin
        if en_turno:
            return turno['nombre']
    return 'Sin turno'


def auditoria(usuario, entidad, objeto, accion, anterior='', nuevo=''):
    from .models import RegistroAuditoria

    RegistroAuditoria.objects.create(
        usuario=usuario,
        entidad=entidad,
        objeto_id=str(getattr(objeto, 'pk', objeto or '')),
        accion=accion,
        valor_anterior=str(anterior or ''),
        valor_nuevo=str(nuevo or ''),
    )



def prefijo_receta(receta):
    """Prefijo breve para identificar lotes y batches por receta."""
    if not receta:
        return 's'
    nombre = slugify(receta.nombre)
    return nombre[:1] if nombre else 'r'
