import json
import re
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone


TRIGGER_RE = re.compile(r'^Trigger_\d+_(\d{8})_(\d{6})$')


def _resultados_path():
    return Path(settings.BASE_DIR) / 'RECUPERADO_RESULTADOS_ANALISIS_SALIDA_ROLLO' / 'RESULTADOS_ANALISIS_SALIDA_ROLLO'


def _leer_resultado(path):
    try:
        metricas = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f'No se pudo leer {path}: {exc}') from exc
    if not isinstance(metricas, dict):
        raise ValueError('El contenido debe ser un objeto JSON.')

    angle = metricas.get('exit_angle_deg')
    if angle is None:
        raise ValueError('Falta exit_angle_deg.')
    try:
        float(angle)
    except (TypeError, ValueError) as exc:
        raise ValueError('exit_angle_deg no es numérico.') from exc

    trigger = path.parent.name
    match = TRIGGER_RE.match(trigger)
    if not match:
        raise ValueError(f'El nombre del trigger no tiene el formato esperado: {trigger}')
    fecha = datetime.strptime(
        f'{match.group(1)} {match.group(2)}', '%Y%m%d %H%M%S',
    )
    fecha = timezone.make_aware(fecha, timezone.get_current_timezone())
    confianza = metricas.get('exit_confidence', 'desconocida')
    observacion = f'Recuperado: confianza {confianza}; origen {trigger}'

    return {
        'batch': trigger,
        'angulo': angle,
        'fecha_hora': fecha.isoformat(),
        'observacion': observacion[:250],
        '_path': path,
        '_fecha': fecha.date(),
    }


def _enviar(url, token, payload, timeout):
    body = json.dumps({key: value for key, value in payload.items() if not key.startswith('_')}).encode('utf-8')
    request = Request(
        url,
        data=body,
        headers={
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json',
        },
        method='POST',
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            response_body = response.read().decode('utf-8')
            return response.status, json.loads(response_body or '{}')
    except HTTPError as exc:
        response_body = exc.read().decode('utf-8')
        try:
            details = json.loads(response_body or '{}')
        except json.JSONDecodeError:
            details = {'error': response_body or str(exc)}
        return exc.code, details
    except (OSError, URLError) as exc:
        raise ConnectionError(str(exc)) from exc


class Command(BaseCommand):
    help = 'Envía una muestra de resultados recuperados a la API de inspecciones.'

    def add_arguments(self, parser):
        parser.add_argument('--lote', required=True, help='Código del lote en curso.')
        parser.add_argument('--limit', type=int, default=20, help='Cantidad máxima de resultados (por defecto: 20).')
        parser.add_argument('--fecha', help='Filtra por fecha de captura con formato YYYY-MM-DD.')
        parser.add_argument('--url', default='http://127.0.0.1:8000/api/v1/inspecciones/',
                            help='URL de la API de inspecciones.')
        parser.add_argument('--token', default=None, help='Token de captura; por defecto usa AZA_CAPTURE_TOKEN.')
        parser.add_argument('--timeout', type=float, default=10, help='Tiempo máximo de espera HTTP en segundos.')
        parser.add_argument('--dry-run', action='store_true', help='Muestra los datos sin enviarlos.')

    def handle(self, *args, **options):
        if options['limit'] < 1:
            raise CommandError('--limit debe ser mayor que cero.')
        if options['timeout'] <= 0:
            raise CommandError('--timeout debe ser mayor que cero.')
        fecha = None
        if options['fecha']:
            try:
                fecha = datetime.strptime(options['fecha'], '%Y-%m-%d').date()
            except ValueError as exc:
                raise CommandError('--fecha debe usar el formato YYYY-MM-DD.') from exc

        token = options['token'] or settings.AZA_CAPTURE_TOKEN
        if not options['dry_run'] and not token:
            raise CommandError('No hay token configurado. Define AZA_CAPTURE_TOKEN o usa --token.')

        archivos = sorted(_resultados_path().glob('*/*/metricas.json'))
        if fecha:
            archivos = [path for path in archivos if path.parent.name[13:21] == fecha.strftime('%Y%m%d')]
        enviados = rechazados = duplicados = errores = 0

        for path in archivos[:options['limit']]:
            try:
                resultado = _leer_resultado(path)
            except ValueError as exc:
                errores += 1
                self.stderr.write(self.style.ERROR(f'{path}: {exc}'))
                continue
            resultado['lote'] = options['lote']
            if options['dry_run']:
                self.stdout.write(json.dumps(
                    {key: value for key, value in resultado.items() if not key.startswith('_')},
                    ensure_ascii=False,
                ))
                enviados += 1
                continue
            try:
                status, respuesta = _enviar(options['url'], token, resultado, options['timeout'])
            except ConnectionError as exc:
                raise CommandError(f'No se pudo conectar con la API: {exc}') from exc
            if status not in (200, 201):
                errores += 1
                self.stderr.write(self.style.ERROR(
                    f'{path.name}: HTTP {status}: {respuesta.get("error", respuesta)}',
                ))
                continue
            if respuesta.get('duplicada'):
                duplicados += 1
            elif respuesta.get('estado') == 'rechazado':
                rechazados += 1
            else:
                enviados += 1

        self.stdout.write(
            f'Resultados procesados: {enviados + rechazados + duplicados}. '
            f'enviados={enviados}, rechazados={rechazados}, '
            f'duplicados={duplicados}, errores={errores}.',
        )
