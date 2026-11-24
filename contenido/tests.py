import json
from datetime import date
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.test import SimpleTestCase

from .management.commands.enviar_resultados_recuperados import _leer_resultado


class ResultadosRecuperadosTests(SimpleTestCase):
    def test_lee_angulo_batch_fecha_y_observacion(self):
        path = Path('metricas.json')
        path = path.parent / 'Trigger_0228_20260714_132025' / path.name
        with patch.object(path.__class__, 'read_text', return_value=json.dumps({
            'exit_angle_deg': 13.5,
            'exit_confidence': 'ALTA',
        })):
            resultado = _leer_resultado(path)

        self.assertEqual(resultado['batch'], 'Trigger_0228_20260714_132025')
        self.assertEqual(resultado['angulo'], 13.5)
        self.assertEqual(resultado['_fecha'], date(2026, 7, 14))
        self.assertIn('confianza ALTA', resultado['observacion'])

    @patch('contenido.management.commands.enviar_resultados_recuperados._resultados_path')
    def test_dry_run_no_envia_y_respeta_limite(self, resultados_path):
        resultados_path.return_value.glob.return_value = []
        call_command('enviar_resultados_recuperados', lote='AZA-2026-001', dry_run=True, limit=1)
        resultados_path.return_value.glob.assert_called_once_with('*/*/metricas.json')
