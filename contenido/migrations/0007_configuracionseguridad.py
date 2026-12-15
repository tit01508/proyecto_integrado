from django.db import migrations, models


def crear_configuracion_inicial(apps, schema_editor):
    configuracion = apps.get_model('contenido', 'ConfiguracionSeguridad')
    configuracion.objects.get_or_create(
        pk=1,
        defaults={
            'max_intentos_admin': 3,
            'bloqueo_admin_segundos': 20,
            'max_intentos_usuarios': 3,
            'bloqueo_usuarios_segundos': 20,
            'max_intentos_ip': 60,
            'ventana_ip_segundos': 900,
            'bloqueo_ip_segundos': 900,
        },
    )


class Migration(migrations.Migration):

    dependencies = [
        ('contenido', '0006_query_indexes'),
    ]

    operations = [
        migrations.CreateModel(
            name='ConfiguracionSeguridad',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('max_intentos_admin', models.PositiveSmallIntegerField(default=3)),
                ('bloqueo_admin_segundos', models.PositiveIntegerField(default=20)),
                ('max_intentos_usuarios', models.PositiveSmallIntegerField(default=3)),
                ('bloqueo_usuarios_segundos', models.PositiveIntegerField(default=20)),
                ('max_intentos_ip', models.PositiveSmallIntegerField(default=60)),
                ('ventana_ip_segundos', models.PositiveIntegerField(default=900)),
                ('bloqueo_ip_segundos', models.PositiveIntegerField(default=900)),
                ('actualizado', models.DateTimeField(auto_now=True)),
            ],
            options={
                'verbose_name': 'configuración de seguridad',
                'verbose_name_plural': 'configuración de seguridad',
            },
        ),
        migrations.RunPython(crear_configuracion_inicial, migrations.RunPython.noop),
    ]
