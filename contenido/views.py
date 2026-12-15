import csv
import hashlib
from datetime import datetime, time, timedelta
import json
import re
import secrets
from decimal import Decimal, InvalidOperation
from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.db.models import Avg, Count, Q
from django.db.models.functions import ExtractHour
from django.http import FileResponse, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt
from usuarios.models import Usuario
from usuarios.views import admin_required, emitir_token_recuperacion, supervisor_required, usuario_required
from .forms import ConfiguracionSeguridadForm, InspeccionEstadoForm, InspeccionForm, LoteForm, RecetaForm, UsuarioForm
from .models import Batch, ConfiguracionSeguridad, Evento, Inspeccion, Lote, Receta, RegistroAuditoria
from .utils import auditoria, intervalo_turno, prefijo_receta, turno_actual

def home(request):
    if request.session.get('admin_id') or request.session.get('usuario_id'):
        return redirect('dashboard')
    return redirect('login')

@usuario_required
def dashboard(request):
    ahora = timezone.localtime()
    turno, inicio_turno = turno_actual(ahora)

    qs = Inspeccion.objects.select_related('lote', 'receta', 'batch', 'operador')
    es_operador = request.es_operador
    if es_operador:
        # Los operadores solo consultan inspecciones de su turno vigente.
        qs = qs.filter(fecha_hora__gte=inicio_turno, fecha_hora__lte=ahora)

    receta_filtro = request.GET.get('receta', '').strip()
    lote_filtro = request.GET.get('lote', '').strip()
    desde_texto = request.GET.get('desde', '').strip()
    hasta_texto = request.GET.get('hasta', '').strip()
    operador_filtro = request.GET.get('operador', '').strip() if not es_operador else ''
    turno_filtro = request.GET.get('turno', '').strip() if not es_operador else ''

    if receta_filtro.isdigit():
        qs = qs.filter(receta_id=int(receta_filtro))
    else:
        receta_filtro = ''

    if lote_filtro.isdigit():
        qs = qs.filter(lote_id=int(lote_filtro))
    else:
        lote_filtro = ''

    zona = timezone.get_current_timezone()
    desde = parse_date(desde_texto) if desde_texto else None
    hasta = parse_date(hasta_texto) if hasta_texto else None
    if desde:
        desde_dt = timezone.make_aware(datetime.combine(desde, time.min), zona)
        qs = qs.filter(fecha_hora__gte=desde_dt)
    else:
        desde_texto = ''
    if hasta:
        hasta_dt = timezone.make_aware(datetime.combine(hasta + timedelta(days=1), time.min), zona)
        qs = qs.filter(fecha_hora__lt=hasta_dt)
    else:
        hasta_texto = ''

    codigos_turno = {item['codigo'] for item in settings.AZA_TURNOS}
    if turno_filtro not in codigos_turno:
        turno_filtro = ''
    if turno_filtro:
        turno_config = next(item for item in settings.AZA_TURNOS if item['codigo'] == turno_filtro)
        hora_inicio = int(turno_config['inicio'].split(':')[0])
        hora_fin = int(turno_config['fin'].split(':')[0])
        qs = qs.annotate(_hora_turno_filtro=ExtractHour('fecha_hora'))
        if hora_inicio < hora_fin:
            qs = qs.filter(_hora_turno_filtro__gte=hora_inicio, _hora_turno_filtro__lt=hora_fin)
        else:
            qs = qs.filter(Q(_hora_turno_filtro__gte=hora_inicio) | Q(_hora_turno_filtro__lt=hora_fin))

    operadores_filtro = Usuario.objects.filter(
        perfil__slug='operador', activo=True,
    ).order_by('nombre')
    operadores_ids = set(operadores_filtro.values_list('pk', flat=True))
    if operador_filtro.isdigit() and int(operador_filtro) in operadores_ids:
        qs = qs.filter(operador_id=int(operador_filtro))
    else:
        operador_filtro = ''

    resumen = qs.aggregate(
        total=Count('id'),
        aprobadas=Count('id', filter=Q(estado='aprobado')),
        rechazadas=Count('id', filter=Q(estado='rechazado')),
        sin_receta=Count('id', filter=Q(estado='sin_receta')),
        promedio=Avg('angulo'),
    )
    total = resumen['total'] or 0

    operadores_produccion = []
    for fila in qs.filter(operador__perfil__slug='operador').values(
        'operador_id', 'operador__nombre',
    ).annotate(
        total=Count('id'),
        aprobadas=Count('id', filter=Q(estado='aprobado')),
        rechazadas=Count('id', filter=Q(estado='rechazado')),
        sin_receta=Count('id', filter=Q(estado='sin_receta')),
    ).order_by('-total', '-aprobadas', '-rechazadas', 'operador__nombre'):
        cantidad = fila['total'] or 0
        fila['nombre'] = fila['operador__nombre']
        fila['aprobadas_pct'] = round(fila['aprobadas'] * 100 / cantidad) if cantidad else 0
        fila['rechazadas_pct'] = round(fila['rechazadas'] * 100 / cantidad) if cantidad else 0
        fila['sin_receta_pct'] = max(0, 100 - fila['aprobadas_pct'] - fila['rechazadas_pct'])
        operadores_produccion.append(fila)

    operador_mas_aprobaciones = max(operadores_produccion, key=lambda fila: fila['aprobadas'], default=None)
    operador_mas_rechazos = max(operadores_produccion, key=lambda fila: fila['rechazadas'], default=None)

    hay_filtros_tendencia = request.GET.get('filtro_tendencia') == '1'
    mostrar_aprobados = not hay_filtros_tendencia or request.GET.get('mostrar_aprobados') == '1'
    mostrar_rechazados = not hay_filtros_tendencia or request.GET.get('mostrar_rechazados') == '1'
    estados_tendencia = []
    if mostrar_aprobados:
        estados_tendencia.append('aprobado')
    if mostrar_rechazados:
        estados_tendencia.append('rechazado')
    qs_tendencia = qs.filter(estado__in=estados_tendencia) if estados_tendencia else qs.none()
    total_tendencia = qs_tendencia.count()
    tendencia = list(qs_tendencia.order_by('-fecha_hora')[:120])
    tendencia.reverse()
    # Enfocar la escala del gráfico en los valores consultados. La escala fija
    # de 0–360° hacía casi invisible una variación pequeña (por ejemplo 12–18°).
    valores_grafico = [float(inspeccion.angulo) for inspeccion in tendencia]
    limites_receta = None
    receta_contexto = None
    if receta_filtro:
        receta_contexto = Receta.objects.filter(pk=receta_filtro).first()
    if receta_contexto is None and lote_filtro:
        lote_contexto = Lote.objects.select_related('receta').filter(pk=lote_filtro).first()
        receta_contexto = lote_contexto.receta if lote_contexto else None
    if receta_contexto is None and not receta_filtro and not lote_filtro:
        lote_actual = Lote.objects.select_related('receta').filter(
            estado='en_curso',
        ).order_by('-inicio').first()
        if lote_actual and lote_actual.receta_id and lote_actual.receta.activa:
            receta_contexto = lote_actual.receta
        else:
            receta_contexto = Receta.objects.filter(activa=True).order_by('nombre').first()
    if receta_contexto:
        limites_receta = (float(receta_contexto.limite_min), float(receta_contexto.limite_max))
        valores_grafico.extend(limites_receta)
    if valores_grafico:
        minimo_grafico = max(0, min(valores_grafico))
        maximo_grafico = min(360, max(valores_grafico))
        rango = maximo_grafico - minimo_grafico
        margen = max(rango * 0.15, 2)
        minimo_grafico = max(0, minimo_grafico - margen)
        maximo_grafico = min(360, maximo_grafico + margen)
        if maximo_grafico - minimo_grafico < 10:
            centro = (maximo_grafico + minimo_grafico) / 2
            minimo_grafico = max(0, centro - 5)
            maximo_grafico = min(360, centro + 5)
    else:
        minimo_grafico, maximo_grafico = 0, 360
    amplitud_grafico = maximo_grafico - minimo_grafico or 1
    eje_grafico = []
    for indice in range(5):
        valor = maximo_grafico - (amplitud_grafico * indice / 4)
        y_eje = 30 + (190 * indice / 4)
        eje_grafico.append({'y': f'{y_eje:.1f}', 'valor': f'{valor:.1f}'.rstrip('0').rstrip('.')})

    puntos = []
    for indice, inspeccion in enumerate(tendencia):
        x = 50 + (900 * indice / max(len(tendencia) - 1, 1))
        y = 220 - ((float(inspeccion.angulo) - minimo_grafico) / amplitud_grafico * 190)
        color = {
            'aprobado': '#2478c5',
            'rechazado': '#c83e54',
            'sin_receta': '#d69b26',
        }.get(inspeccion.estado, '#2478c5')
        puntos.append({
            'x': f'{x:.1f}', 'y': f'{y:.1f}', 'color': color,
            'angulo': inspeccion.angulo, 'hora': timezone.localtime(inspeccion.fecha_hora),
            'lote': inspeccion.lote.codigo, 'batch': inspeccion.batch.numero,
            'estado': inspeccion.get_estado_display(),
            'operador': inspeccion.operador.nombre if inspeccion.operador_id else 'Sin operador',
            'turno': inspeccion.turno_nombre,
        })
    linea_puntos = ' '.join(f"{p['x']},{p['y']}" for p in puntos)

    tolerancia = None
    if receta_contexto:
        tolerancia = {
            'min': receta_contexto.limite_min,
            'max': receta_contexto.limite_max,
            'y': f"{220 - ((float(receta_contexto.limite_max) - minimo_grafico) / amplitud_grafico * 190):.1f}",
            'alto': f"{((float(receta_contexto.limite_max) - float(receta_contexto.limite_min)) / amplitud_grafico * 190):.1f}",
        }

    recetas_produccion = []
    for fila in qs.values('receta__nombre').annotate(
        total=Count('id'),
        aprobadas=Count('id', filter=Q(estado='aprobado')),
        rechazadas=Count('id', filter=Q(estado='rechazado')),
        sin_receta=Count('id', filter=Q(estado='sin_receta')),
    ).order_by('-total')[:8]:
        cantidad = fila['total'] or 0
        fila['nombre'] = fila['receta__nombre'] or 'Sin receta'
        fila['aprobadas_pct'] = round(fila['aprobadas'] * 100 / cantidad) if cantidad else 0
        fila['rechazadas_pct'] = round(fila['rechazadas'] * 100 / cantidad) if cantidad else 0
        fila['sin_receta_pct'] = max(0, 100 - fila['aprobadas_pct'] - fila['rechazadas_pct'])
        recetas_produccion.append(fila)

    turnos_stats = {}
    por_hora = (qs.annotate(hora=ExtractHour('fecha_hora'))
                .values('hora', 'estado')
                .annotate(total=Count('id')))
    for fila in por_hora:
        hora = fila['hora']
        if hora is None:
            continue
        for configuracion in settings.AZA_TURNOS:
            inicio = int(configuracion['inicio'].split(':')[0])
            fin = int(configuracion['fin'].split(':')[0])
            dentro = inicio <= hora < fin if inicio < fin else hora >= inicio or hora < fin
            if dentro:
                cubo = turnos_stats.setdefault(configuracion['codigo'], {
                    'total': 0, 'aprobadas': 0, 'rechazadas': 0, 'sin_receta': 0,
                })
                cubo['total'] += fila['total']
                campo = {'aprobado': 'aprobadas', 'rechazado': 'rechazadas',
                         'sin_receta': 'sin_receta'}.get(fila['estado'])
                if campo:
                    cubo[campo] += fila['total']
                break

    turnos_produccion = []
    for configuracion in settings.AZA_TURNOS:
        datos = turnos_stats.get(configuracion['codigo'], {
            'total': 0, 'aprobadas': 0, 'rechazadas': 0, 'sin_receta': 0,
        })
        datos = dict(datos)
        datos['nombre'] = configuracion['nombre']
        datos['horario'] = f"{configuracion['inicio']} a {configuracion['fin']}"
        datos['aprobadas_pct'] = round(datos['aprobadas'] * 100 / datos['total']) if datos['total'] else 0
        datos['rechazadas_pct'] = round(datos['rechazadas'] * 100 / datos['total']) if datos['total'] else 0
        datos['sin_receta_pct'] = max(0, 100 - datos['aprobadas_pct'] - datos['rechazadas_pct'])
        turnos_produccion.append(datos)

    lotes_produccion = []
    for fila in qs.values('lote__codigo').annotate(
        total=Count('id'),
        aprobadas=Count('id', filter=Q(estado='aprobado')),
        rechazadas=Count('id', filter=Q(estado='rechazado')),
        sin_receta=Count('id', filter=Q(estado='sin_receta')),
    ).order_by('-total')[:10]:
        cantidad = fila['total'] or 0
        fila['nombre'] = fila['lote__codigo']
        fila['aprobadas_pct'] = round(fila['aprobadas'] * 100 / cantidad) if cantidad else 0
        fila['rechazadas_pct'] = round(fila['rechazadas'] * 100 / cantidad) if cantidad else 0
        fila['sin_receta_pct'] = max(0, 100 - fila['aprobadas_pct'] - fila['rechazadas_pct'])
        lotes_produccion.append(fila)

    contexto = {
        'es_operador': es_operador,
        'turno_actual': turno,
        'total': total,
        'aprobadas': resumen['aprobadas'] or 0,
        'rechazadas': resumen['rechazadas'] or 0,
        'sin_receta': resumen['sin_receta'] or 0,
        'promedio': resumen['promedio'],
        'aprobadas_pct': round((resumen['aprobadas'] or 0) * 100 / total) if total else 0,
        'rechazadas_pct': round((resumen['rechazadas'] or 0) * 100 / total) if total else 0,
        'sin_receta_pct': round((resumen['sin_receta'] or 0) * 100 / total) if total else 0,
        'desde_filtro': desde_texto,
        'hasta_filtro': hasta_texto,
        'receta_filtro': receta_filtro,
        'lote_filtro': lote_filtro,
        'operador_filtro': operador_filtro,
        'turno_filtro': turno_filtro,
        'operadores_filtro': operadores_filtro,
        'turnos_filtro': settings.AZA_TURNOS,
        'recetas_filtro': Receta.objects.order_by('nombre'),
        'lotes_filtro': Lote.objects.order_by('-inicio'),
        'tendencia': tendencia,
        'total_tendencia': total_tendencia,
        'mostrar_aprobados': mostrar_aprobados,
        'mostrar_rechazados': mostrar_rechazados,
        'puntos': puntos,
        'hora_inicio_grafico': puntos[0]['hora'] if puntos else None,
        'hora_fin_grafico': puntos[-1]['hora'] if puntos else None,
        'linea_puntos': linea_puntos,
        'eje_grafico': eje_grafico,
        'tolerancia': tolerancia,
        'recetas_produccion': recetas_produccion,
        'turnos_produccion': turnos_produccion,
        'lotes_produccion': lotes_produccion,
        'operadores_produccion': operadores_produccion,
        'operador_mas_aprobaciones': operador_mas_aprobaciones,
        'operador_mas_rechazos': operador_mas_rechazos,
    }
    return render(request, 'contenido/dashboard.html', contexto)

@usuario_required
def historial(request):
    qs=Inspeccion.objects.select_related('lote','receta','operador','batch')
    codigo=request.GET.get('lote','').strip(); estado=request.GET.get('estado',''); receta=request.GET.get('receta','')
    desde=request.GET.get('desde',''); hasta=request.GET.get('hasta','')
    if request.es_operador:
        turno, inicio_turno = turno_actual()
        qs = qs.filter(fecha_hora__gte=inicio_turno, fecha_hora__lte=timezone.now())
    if codigo: qs=qs.filter(lote__codigo__icontains=codigo)
    if estado: qs=qs.filter(estado=estado)
    if not request.es_operador:
        if receta.isdigit(): qs=qs.filter(receta_id=int(receta))
        desde_fecha=parse_date(desde) if desde else None
        hasta_fecha=parse_date(hasta) if hasta else None
        if desde_fecha: qs=qs.filter(fecha_hora__date__gte=desde_fecha)
        if hasta_fecha: qs=qs.filter(fecha_hora__date__lte=hasta_fecha)
    return render(request,'contenido/historial.html',{'inspecciones':qs[:300], 'recetas':Receta.objects.all(),
      'filtros':request.GET,'cantidad':qs.count(),'estados':Inspeccion.ESTADOS,
      'solo_turno':request.es_operador,'turno_actual':turno_actual()[0] if request.es_operador else None})

@supervisor_required
def exportar(request):
    qs=Inspeccion.objects.select_related('lote','receta','operador','batch').all()
    for key,lookup in [('lote','lote__codigo__icontains'),('estado','estado'),('receta','receta_id'),('desde','fecha_hora__date__gte'),('hasta','fecha_hora__date__lte')]:
        value=request.GET.get(key)
        if not value: continue
        if key in ('desde','hasta'):
            value=parse_date(value)
            if value is None: continue
        elif key == 'receta':
            if not value.isdigit(): continue
            value=int(value)
        qs=qs.filter(**{lookup:value})
    response=HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition']='attachment; filename="inspecciones_aza.csv"'
    response.write('\ufeff')
    writer=csv.writer(response,delimiter=';'); writer.writerow(['Fecha y hora','Operador de turno','Lote','Receta','Batch','Ángulo','Límite mínimo','Límite máximo','Estado','Observación'])
    for i in qs:
        fila=[timezone.localtime(i.fecha_hora).strftime('%Y-%m-%d %H:%M:%S'),i.operador.nombre if i.operador else 'No registrado',i.lote.codigo,i.receta.nombre if i.receta else 'Sin receta',i.batch,i.angulo,i.limite_min,i.limite_max,i.get_estado_display(),i.observacion]
        writer.writerow([_csv_safe_value(valor) for valor in fila])
    return response


def _csv_safe_value(value):
    if value is None:
        return ''
    value = str(value)
    if value.lstrip().startswith(('=', '+', '-', '@')):
        return "'" + value
    return value


@admin_required
def auditoria_lista(request):
    registros = RegistroAuditoria.objects.select_related('usuario')[:300]
    return render(request, 'contenido/auditoria.html', {'registros': registros})

@usuario_required
def nueva_inspeccion(request):
    form = InspeccionForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        lote = form.cleaned_data['lote']
        receta = lote.receta if lote.receta and lote.receta.activa else None
        if receta is None:
            receta = Receta.objects.filter(activa=True).order_by('nombre').first()
        minimo = receta.limite_min if receta else None
        maximo = receta.limite_max if receta else None
        estado = form.cleaned_data['estado']
        with transaction.atomic():
            batch = _resolver_batch(lote, form.cleaned_data['batch'])
            item = Inspeccion.objects.create(
                lote=lote, batch=batch, receta=receta, operador=request.usuario,
                angulo=form.cleaned_data['angulo'], limite_min=minimo, limite_max=maximo,
                estado=estado, observacion=form.cleaned_data['observacion'],
            )
            Evento.objects.create(
                lote=item.lote, usuario=request.usuario,
                descripcion=f'Inspección {item.batch.numero} registrada: {item.estado}',
            )
        messages.success(request, f'Inspección guardada como {item.get_estado_display().lower()}.')
        return redirect('dashboard')
    return render(request, 'contenido/formulario.html', {
        'form': form, 'titulo': 'Registrar inspección', 'volver': 'dashboard',
        'turno_actual': turno_actual()[0],
    })


@usuario_required
def inspeccion_cambiar_estado(request, pk):
    inspeccion = get_object_or_404(
        Inspeccion.objects.select_related('lote', 'batch', 'operador'), pk=pk,
    )
    if request.es_operador:
        _, inicio_turno = turno_actual()
        if inspeccion.fecha_hora < inicio_turno or inspeccion.fecha_hora > timezone.now():
            return HttpResponseForbidden('Solo puedes cambiar inspecciones de tu turno actual.')

    form = InspeccionEstadoForm(request.POST or None, initial={'estado': inspeccion.estado})
    if request.method == 'POST' and form.is_valid():
        estado_anterior = inspeccion.estado
        inspeccion.estado = form.cleaned_data['estado']
        if inspeccion.estado != estado_anterior:
            with transaction.atomic():
                inspeccion.save(update_fields=['estado'])
                Evento.objects.create(
                    lote=inspeccion.lote, usuario=request.usuario,
                    descripcion=(f'Estado de inspección {inspeccion.batch.numero} cambiado '
                                 f'de {estado_anterior} a {inspeccion.estado}'),
                )
        messages.success(request, 'Estado de inspección actualizado.')
        return redirect('historial')
    return render(request, 'contenido/formulario.html', {
        'form': form, 'titulo': f'Cambiar estado · {inspeccion.lote.codigo} · {inspeccion.batch.numero}',
        'volver': 'historial', 'inspeccion': inspeccion,
    })

@supervisor_required
def trazabilidad(request):
    codigo=request.GET.get('lote','').strip(); lote=None
    if codigo: lote=Lote.objects.filter(codigo__iexact=codigo).select_related('receta').first()
    return render(request,'contenido/trazabilidad.html',{'codigo':codigo,'lote':lote,
      'inspecciones':lote.inspecciones.select_related('receta','operador').order_by('fecha_hora') if lote else [],'eventos':lote.eventos.select_related('usuario').order_by('fecha_hora') if lote else []})

@usuario_required
def resultado_imagen(request, batch_numero):
    coincidencia = re.fullmatch(r'Trigger_\d+_(\d{8})_(\d{6})', batch_numero)
    if not coincidencia:
        return HttpResponse('No existe una imagen para este resultado.', status=404)
    fecha = coincidencia.group(1)
    carpeta_fecha = f'{fecha[:4]}-{fecha[4:6]}-{fecha[6:8]}'
    raiz = (settings.BASE_DIR / 'RECUPERADO_RESULTADOS_ANALISIS_SALIDA_ROLLO' /
            'RESULTADOS_ANALISIS_SALIDA_ROLLO').resolve()
    imagen = (raiz / carpeta_fecha / batch_numero / 'resultado_analisis.png').resolve()
    if raiz not in imagen.parents or not imagen.is_file():
        return HttpResponse('No se encontró la imagen del resultado.', status=404)
    return FileResponse(imagen.open('rb'), content_type='image/png')

@admin_required
def recetas(request):
    return render(request,'contenido/admin_list.html',{'items':Receta.objects.all(),'titulo':'Recetas','crear':'receta_nueva','editar':'receta_editar','borrar':'receta_borrar','tipo':'recetas'})

@admin_required
def receta_nueva(request): return _form(request,RecetaForm,'Crear receta','recetas')
@admin_required
def receta_editar(request,pk): return _form(request,RecetaForm,'Editar receta','recetas',get_object_or_404(Receta,pk=pk))

@admin_required
@require_POST
def receta_borrar(request,pk):
    obj=get_object_or_404(Receta,pk=pk)
    anterior=_snapshot(obj)
    obj.activa=not obj.activa
    obj.save(update_fields=['activa'])
    accion='activada' if obj.activa else 'desactivada'
    auditoria(request.admin,'receta',obj,accion,anterior,_snapshot(obj))
    messages.success(request,f'Receta {accion}.')
    return redirect('recetas')

@admin_required
def lotes(request):
    return render(request,'contenido/admin_list.html',{'items':Lote.objects.select_related('receta').all(),'titulo':'Lotes de producción','crear':'lote_nuevo','editar':'lote_editar','borrar':'lote_cerrar','tipo':'lotes'})
@admin_required
def lote_nuevo(request): return _form(request,LoteForm,'Crear lote','lotes')
@admin_required
def lote_editar(request,pk): return _form(request,LoteForm,'Editar lote','lotes',get_object_or_404(Lote,pk=pk))

@admin_required
@require_POST
def lote_cerrar(request,pk):
    lote=get_object_or_404(Lote,pk=pk)
    anterior=_snapshot(lote)
    if lote.estado == 'cerrado' and Lote.objects.filter(estado='en_curso').exclude(pk=lote.pk).exists():
        messages.error(request,'Ya existe un lote en curso. Cierra el lote activo antes de activar otro.')
        return redirect('lotes')
    lote.estado='cerrado' if lote.estado == 'en_curso' else 'en_curso'
    lote.save(update_fields=['estado'])
    accion='cerrado' if lote.estado == 'cerrado' else 'activado'
    Evento.objects.create(lote=lote,usuario=request.admin,descripcion=f'Lote {accion}')
    auditoria(request.admin,'lote',lote,accion,anterior,_snapshot(lote))
    messages.success(request,f'Lote {accion}.')
    return redirect('lotes')

def _form(request, form_class, title, back, instance=None):
    anterior = _snapshot(instance) if instance else ''
    form=form_class(request.POST or None,instance=instance)
    if request.method=='POST' and form.is_valid():
        activas_anteriores = 0
        if isinstance(form, RecetaForm) and form.cleaned_data.get('activa'):
            activas_anteriores = Receta.objects.filter(activa=True).exclude(
                pk=instance.pk if instance else None
            ).count()
        obj=form.save();
        if isinstance(obj, Receta) and obj.activa and activas_anteriores:
            messages.info(request, 'La receta quedó activa y las otras recetas se desactivaron automáticamente.')
        auditoria(request.usuario, obj._meta.verbose_name, obj, 'actualizado' if instance else 'creado',
                  anterior, _snapshot(obj))
        if isinstance(obj,Lote): Evento.objects.create(lote=obj,usuario=request.admin,descripcion='Lote creado o actualizado')
        messages.success(request,'Cambios guardados correctamente.'); return redirect(back)
    return render(request,'contenido/formulario.html',{'form':form,'titulo':title,'volver':back})

@supervisor_required
def usuarios(request):
    items = Usuario.objects.select_related('perfil').all()
    if request.es_supervisor:
        items = items.filter(perfil__slug='operador')
    items = list(items)
    ahora = timezone.now()
    for item in items:
        item.bloqueo_vigente = bool(item.bloqueado_hasta and item.bloqueado_hasta > ahora)
    return render(request,'contenido/admin_list.html',{'items':items,'titulo':'Operadores' if request.es_supervisor else 'Usuarios','crear':'usuario_nuevo','tipo':'usuarios','solo_desbloqueo':request.es_supervisor})


@supervisor_required
@require_POST
def usuario_desbloquear(request, pk):
    user = get_object_or_404(Usuario.objects.select_related('perfil'), pk=pk)
    if not user.perfil_id or user.perfil.slug != 'operador':
        return HttpResponse('Solo se puede desbloquear una cuenta de operador.', status=403)
    user.intentos_fallidos = 0
    user.bloqueado_hasta = None
    user.save(update_fields=['intentos_fallidos', 'bloqueado_hasta'])
    RegistroAuditoria.objects.create(
        usuario=request.usuario, entidad='usuario', objeto_id=str(user.pk),
        accion='desbloqueo_supervisor', valor_anterior='Bloqueo o intentos fallidos',
        valor_nuevo='Cuenta de operador habilitada',
    )
    messages.success(request, f'Cuenta de {user.nombre} habilitada para iniciar sesión.')
    return redirect('usuarios')


@admin_required
def seguridad(request):
    configuracion, _ = ConfiguracionSeguridad.objects.get_or_create(pk=1)
    form = ConfiguracionSeguridadForm(request.POST or None, instance=configuracion)
    if request.method == 'POST' and form.is_valid():
        form.save()
        RegistroAuditoria.objects.create(
            usuario=request.admin, entidad='seguridad', objeto_id='1',
            accion='parametros_actualizados', valor_nuevo=(
                f"Administrador: {configuracion.max_intentos_admin} intentos / {configuracion.bloqueo_admin_segundos}s; "
                f"otros usuarios: {configuracion.max_intentos_usuarios} intentos / {configuracion.bloqueo_usuarios_segundos}s; "
                f"IP: {configuracion.max_intentos_ip} solicitudes cada {configuracion.ventana_ip_segundos}s / "
                f"bloqueo {configuracion.bloqueo_ip_segundos}s"
            ),
        )
        messages.success(request, 'Parámetros de acceso actualizados.')
        return redirect('seguridad')
    return render(request, 'contenido/formulario.html', {
        'form': form, 'titulo': 'Parámetros de seguridad', 'volver': 'dashboard',
        'descripcion': 'Configura los intentos fallidos y el tiempo de bloqueo por tipo de cuenta.',
    })


@usuario_required
def acerca(request):
    return render(request, 'contenido/acerca.html')
@admin_required
def usuario_nuevo(request):
    form=UsuarioForm(request.POST or None)
    if request.method=='POST' and form.is_valid():
        data=form.cleaned_data
        user=Usuario(
            nombre=data['nombre'], email=data['email'], perfil=data['perfil'],
            activo=data['activo'], requiere_definir_password=False,
        )
        user.set_password(data['password'])
        user.save()
        auditoria(request.admin, 'usuario', user, 'creado', '', _snapshot(user))
        estado = 'activo' if user.activo else 'inactivo'
        messages.success(request, f'Usuario creado {estado}. Ya puede iniciar sesión con la contraseña definida.')
        return redirect('usuarios')
    return render(request,'contenido/formulario.html',{'form':form,'titulo':'Crear usuario','volver':'usuarios'})

@admin_required
def usuario_editar(request,pk):
    user=get_object_or_404(Usuario,pk=pk)
    form=UsuarioForm(request.POST or None,usuario_id=user.pk,initial={'nombre':user.nombre,'email':user.email,'perfil':user.perfil_id,'activo':user.activo})
    if request.method=='POST' and form.is_valid():
        anterior = _snapshot(user)
        era_admin = user.es_admin
        estaba_activo = user.activo
        data=form.cleaned_data; user.nombre=data['nombre']; user.email=data['email']; user.perfil=data['perfil']; user.activo=data['activo']
        if data.get('password'):
            user.set_password(data['password'])
            user.requiere_definir_password = False
            user.intentos_fallidos = 0
            user.bloqueado_hasta = None
        if user.pk == request.admin.pk and not user.es_admin:
            form.add_error('perfil', 'No puedes quitarte el rol de administrador desde tu propia sesión.')
            return render(request,'contenido/formulario.html',{'form':form,'titulo':'Editar usuario','volver':'usuarios'})
        if era_admin and estaba_activo and (not user.es_admin or not user.activo) and Usuario.objects.filter(activo=True, perfil__slug='administrador').count() <= 1:
            campo = 'perfil' if not user.es_admin else 'activo'
            form.add_error(campo, 'Debe mantenerse al menos un administrador activo y con su rol.')
            return render(request,'contenido/formulario.html',{'form':form,'titulo':'Editar usuario','volver':'usuarios'})
        user.save(); auditoria(request.admin, 'usuario', user, 'actualizado', anterior, _snapshot(user)); messages.success(request,'Usuario actualizado.'); return redirect('usuarios')
    return render(request,'contenido/formulario.html',{'form':form,'titulo':'Editar usuario','volver':'usuarios'})

@admin_required
@require_POST
def usuario_toggle(request,pk):
    user=get_object_or_404(Usuario,pk=pk)
    if user.es_admin and user.activo and Usuario.objects.filter(activo=True, perfil__slug='administrador').count() <= 1:
        messages.error(request, 'Debe mantenerse al menos un administrador activo.')
        return redirect('usuarios')
    anterior = _snapshot(user)
    user.activo=not user.activo
    user.save(update_fields=['activo'])
    auditoria(request.admin, 'usuario', user, 'desactivado' if not user.activo else 'activado', anterior, _snapshot(user))
    if user.activo and user.requiere_definir_password:
        try:
            emitir_token_recuperacion(user, request)
            messages.success(request,'Cuenta activada y enlace para definir contraseña enviado.')
        except Exception:
            messages.warning(request,'Cuenta activada, pero no se pudo enviar el correo de acceso.')
            return redirect('usuarios')
    messages.success(request,'Estado de cuenta actualizado.'); return redirect('usuarios')


def _snapshot(obj):
    if obj is None:
        return ''
    values = {}
    for field in obj._meta.concrete_fields:
        if field.name in ('password', 'password_hash'):
            continue
        value = getattr(obj, field.attname)
        values[field.name] = value.isoformat() if hasattr(value, 'isoformat') else str(value)
    return json.dumps(values, ensure_ascii=False, sort_keys=True)


def _resolver_batch(lote, numero, fecha_hora=None):
    numero = str(numero or '').strip()[:50]
    if not numero:
        prefijo = prefijo_receta(lote.receta)
        base = f'{prefijo}-{lote.pk}-batch-'
        existentes = set(lote.batches.values_list('numero', flat=True))
        correlativo = 1
        numero = f'{base}{correlativo:03d}'
        while numero in existentes:
            correlativo += 1
            numero = f'{base}{correlativo:03d}'
    batch, _ = Batch.objects.get_or_create(
        lote=lote,
        numero=numero,
        defaults={'fecha_hora_trigger': fecha_hora or timezone.now()},
    )
    return batch


@csrf_exempt
@require_POST
def recibir_inspeccion_api(request):
    expected = settings.AZA_CAPTURE_TOKEN
    supplied = request.headers.get('Authorization', '')
    if supplied.startswith('Bearer '):
        supplied = supplied[7:].strip()
    else:
        supplied = ''
    if not expected:
        return JsonResponse({'error':'La recepción de inspecciones no está configurada.'},status=503)
    if not secrets.compare_digest(supplied.encode('utf-8'), expected.encode('utf-8')):
        return JsonResponse({'error':'Token de captura inválido.'},status=401)
    try:
        data=json.loads(request.body or '{}')
    except (json.JSONDecodeError,UnicodeDecodeError):
        return JsonResponse({'error':'El cuerpo debe ser JSON válido.'},status=400)
    if not isinstance(data, dict):
        return JsonResponse({'error':'El cuerpo JSON debe ser un objeto.'},status=400)
    codigo=str(data.get('lote','')).strip()
    if not codigo: return JsonResponse({'campo':'lote','error':'Este campo es obligatorio.'},status=400)
    try: angulo=Decimal(str(data['angulo']))
    except (KeyError,InvalidOperation,TypeError,ValueError):
        return JsonResponse({'campo':'angulo','error':'Ingresa un ángulo numérico válido.'},status=400)
    if not angulo.is_finite(): return JsonResponse({'campo':'angulo','error':'El ángulo debe ser un número finito.'},status=400)
    if not Decimal('0') <= angulo <= Decimal('360'):
        return JsonResponse({'campo':'angulo','error':'El ángulo debe estar entre 0° y 360°.'},status=400)
    fecha_hora=None
    if data.get('fecha_hora'):
        fecha_hora=parse_datetime(str(data['fecha_hora']))
        if fecha_hora is None: return JsonResponse({'campo':'fecha_hora','error':'Usa una fecha ISO 8601 válida.'},status=400)
        if timezone.is_naive(fecha_hora): fecha_hora=timezone.make_aware(fecha_hora)
    lote=Lote.objects.select_related('receta').filter(codigo=codigo,estado='en_curso').first()
    if lote is None: return JsonResponse({'campo':'lote','error':'No existe un lote en curso con ese código.'},status=404)
    batch_numero = str(data.get('batch','')).strip()[:50]
    if not batch_numero:
        identidad = {
            'lote': lote.codigo,
            'fecha_hora': fecha_hora.isoformat() if fecha_hora else None,
            'angulo': str(angulo),
            'observacion': str(data.get('observacion',''))[:250],
        }
        canonica = json.dumps(identidad, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
        batch_numero = 'auto-' + hashlib.sha256(canonica.encode('utf-8')).hexdigest()[:32]
    receta=lote.receta
    estado='sin_receta'; minimo=maximo=None
    if receta and receta.activa:
        minimo=receta.limite_min; maximo=receta.limite_max
        estado='aprobado' if minimo <= angulo <= maximo else 'rechazado'
    with transaction.atomic():
        batch = _resolver_batch(lote,batch_numero,fecha_hora)
        duplicadas = Inspeccion.objects.filter(lote=lote, batch=batch)
        if fecha_hora:
            duplicadas = duplicadas.filter(fecha_hora=fecha_hora)
        duplicada = duplicadas.first()
        if duplicada:
            return JsonResponse({'id':duplicada.pk,'lote':lote.codigo,'batch':batch.numero,'angulo':str(duplicada.angulo),
                'estado':duplicada.estado,'duplicada':True,
                'fecha_hora':timezone.localtime(duplicada.fecha_hora).isoformat()},status=200)
        item=Inspeccion.objects.create(lote=lote,receta=receta if estado!='sin_receta' else None,
            batch=batch,angulo=angulo,limite_min=minimo,limite_max=maximo,
            **({'fecha_hora':fecha_hora} if fecha_hora else {}),
            estado=estado,observacion=str(data.get('observacion',''))[:250])
        Evento.objects.create(
            lote=lote,
            descripcion=f'Inspección {item.batch or item.pk} recibida por API: {estado}',
        )
    return JsonResponse({'id':item.pk,'lote':lote.codigo,'batch':batch.numero,'angulo':str(item.angulo),'estado':item.estado,
        'limite_min':str(minimo) if minimo is not None else None,'limite_max':str(maximo) if maximo is not None else None,
        'fecha_hora':timezone.localtime(item.fecha_hora).isoformat()},status=201)
