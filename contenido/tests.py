import json
from datetime import date
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.test import Client, SimpleTestCase, TestCase

from .forms import InspeccionForm
from .models import Batch, Inspeccion, Lote, Perfil, Receta
from .management.commands.enviar_resultados_recuperados import _leer_resultado
from usuarios.models import Usuario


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


class FlujosPrincipalesTests(TestCase):
    def setUp(self):
        perfil = Perfil.objects.create(nombre='Administrador', slug='administrador')
        self.admin = Usuario(nombre='Admin de prueba', email='admin-test@example.test', perfil=perfil)
        self.admin.set_password('ClavePrueba-segura-2026!')
        self.admin.save()
        self.receta = Receta.objects.create(
            nombre='Alambron prueba', espesor='8.000', material='Acero',
            limite_min='12.000', limite_max='18.000', activa=True,
        )
        self.lote = Lote.objects.create(codigo='a-2026-11-24-test', receta=self.receta)
        self.client = Client()
        session = self.client.session
        session['admin_id'] = self.admin.pk
        session.save()

    def test_solo_una_receta_queda_activa(self):
        segunda = Receta.objects.create(
            nombre='Receta prueba 2', espesor='9.000', material='Acero',
            limite_min='10.000', limite_max='20.000', activa=True,
        )
        self.receta.refresh_from_db()
        self.assertFalse(self.receta.activa)
        self.assertTrue(segunda.activa)
        self.assertEqual(Receta.objects.filter(activa=True).count(), 1)

    def test_limites_invertidos_de_receta_son_invalidos(self):
        receta = Receta(
            nombre='Rango inválido', espesor='8.000', material='Acero',
            limite_min='18.000', limite_max='12.000',
        )
        with self.assertRaises(ValidationError):
            receta.full_clean()

    def test_formulario_inspeccion_valida_limites_del_angulo(self):
        for angulo in ('0', '12', '18', '360'):
            form = InspeccionForm({'lote': self.lote.pk, 'angulo': angulo})
            self.assertTrue(form.is_valid(), f'El ángulo {angulo} debería aceptarse: {form.errors}')
        for angulo in ('-0.001', '360.001'):
            form = InspeccionForm({'lote': self.lote.pk, 'angulo': angulo})
            self.assertFalse(form.is_valid(), f'El ángulo {angulo} debería rechazarse')

    def test_inspeccion_aprobada_guarda_operador_y_batch(self):
        response = self.client.post('/inspecciones/nueva/', {
            'lote': self.lote.pk, 'batch': 'B-001', 'angulo': '12.000', 'observacion': '',
        })
        self.assertEqual(response.status_code, 302)
        inspeccion = Inspeccion.objects.get()
        self.assertEqual(inspeccion.estado, 'aprobado')
        self.assertEqual(inspeccion.operador, self.admin)
        self.assertEqual(inspeccion.batch.numero, 'B-001')

    def test_inspeccion_fuera_de_tolerancia_se_rechaza(self):
        self.client.post('/inspecciones/nueva/', {
            'lote': self.lote.pk, 'batch': 'B-002', 'angulo': '11.999', 'observacion': '',
        })
        self.assertEqual(Inspeccion.objects.get().estado, 'rechazado')

    def test_historial_omite_enlace_de_imagen_y_mantiene_operador(self):
        template = Path(__file__).resolve().parent / 'templates' / 'contenido' / 'historial.html'
        html = template.read_text(encoding='utf-8')
        self.assertNotIn('Ver imagen', html)
        self.assertIn('Operador de turno', html)

    def test_exportacion_csv_incluye_operador_y_fecha_iso(self):
        batch = Batch.objects.create(lote=self.lote, numero='B-004')
        Inspeccion.objects.create(
            lote=self.lote, receta=self.receta, operador=self.admin, batch=batch,
            angulo='15.000', limite_min='12.000', limite_max='18.000', estado='aprobado',
        )
        response = self.client.get('/inspecciones/exportar/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('text/csv', response['Content-Type'])
        content = response.content.decode('utf-8-sig')
        self.assertRegex(content, r'\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}')
        self.assertIn('Admin de prueba', content)

    @patch('contenido.views.render', return_value=HttpResponse('ok'))
    def test_tendencia_ajusta_eje_a_angulos_consultados(self, render_mock):
        for numero, angulo, estado in [('B-005', '12.000', 'aprobado'), ('B-006', '18.000', 'rechazado')]:
            batch = Batch.objects.create(lote=self.lote, numero=numero)
            Inspeccion.objects.create(
                lote=self.lote, receta=self.receta, operador=self.admin, batch=batch,
                angulo=angulo, limite_min='12.000', limite_max='18.000', estado=estado,
            )
        response = self.client.get('/dashboard/')
        self.assertEqual(response.status_code, 200)
        context = render_mock.call_args.args[2]
        self.assertEqual(len(context['puntos']), 2)
        self.assertNotEqual(context['puntos'][0]['y'], context['puntos'][1]['y'])
        self.assertGreater(float(context['eje_grafico'][0]['valor']), 18)
        self.assertLess(float(context['eje_grafico'][-1]['valor']), 12)
