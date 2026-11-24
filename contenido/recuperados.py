"""Carga idempotente de resultados recuperados al lote de producción activo."""
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils.dateparse import parse_datetime

from .models import Batch, Evento, Inspeccion, Lote


def cargar_resultados_recuperados(usuario=None):
    """Importa resultados pendientes al lote en curso y devuelve el total creado."""
    lote = Lote.objects.select_related('receta').filter(estado='en_curso').order_by('-inicio').first()
    if lote is None:
        return 0

    # Importar aquí para evitar acoplar el arranque de Django al comando CLI.
    from .management.commands.enviar_resultados_recuperados import _leer_resultado, _resultados_path

    directorio = _resultados_path()
    if not directorio.exists():
        return 0

    ya_importados = set(lote.batches.filter(inspecciones__isnull=False)
                        .values_list('numero', flat=True).distinct())
    creados = 0
    receta = lote.receta if lote.receta and lote.receta.activa else None

    for path in sorted(directorio.glob('*/*/metricas.json')):
        # El nombre del directorio corresponde al número de batch, así podemos
        # saltar los archivos ya importados sin volver a leer su JSON.
        if path.parent.name in ya_importados:
            continue
        try:
            resultado = _leer_resultado(path)
            numero = resultado['batch']
            if numero in ya_importados:
                continue
            angulo = Decimal(str(resultado['angulo']))
            if not angulo.is_finite() or not Decimal('0') <= angulo <= Decimal('360'):
                continue
        except (OSError, ValueError, InvalidOperation, TypeError):
            continue

        if receta:
            minimo, maximo = receta.limite_min, receta.limite_max
            estado = 'aprobado' if minimo <= angulo <= maximo else 'rechazado'
        else:
            minimo = maximo = None
            estado = 'sin_receta'

        with transaction.atomic():
            # Guardar la hora original del trigger tanto en el batch como en
            # la inspección, igual que hace la ruta de recepción de la API.
            fecha_hora = parse_datetime(resultado['fecha_hora'])
            batch, _ = Batch.objects.get_or_create(
                lote=lote, numero=numero,
                defaults={'fecha_hora_trigger': fecha_hora},
            )
            inspeccion, creada = Inspeccion.objects.get_or_create(
                lote=lote, batch=batch, fecha_hora=fecha_hora,
                defaults={
                    'receta': receta, 'operador': usuario, 'angulo': angulo,
                    'limite_min': minimo, 'limite_max': maximo, 'estado': estado,
                    'observacion': resultado['observacion'],
                },
            )
            if not creada:
                ya_importados.add(numero)
                continue
            Evento.objects.create(
                lote=lote, usuario=usuario,
                descripcion=f'Resultado recuperado {batch.numero} importado: {estado}',
            )
        ya_importados.add(numero)
        creados += 1

    return creados
