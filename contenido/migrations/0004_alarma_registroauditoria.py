from django.db import migrations, models
import django.db.models.deletion


def crear_alarmas_rechazadas(apps, schema_editor):
    Inspeccion = apps.get_model('contenido', 'Inspeccion')
    Alarma = apps.get_model('contenido', 'Alarma')
    for inspeccion in Inspeccion.objects.filter(estado='rechazado').iterator():
        Alarma.objects.get_or_create(
            inspeccion_id=inspeccion.pk,
            defaults={'mensaje': f'Ángulo {inspeccion.angulo}° fuera de tolerancia.'},
        )


class Migration(migrations.Migration):

    dependencies = [
        ('contenido', '0003_alter_inspeccion_fecha_hora'),
        ('usuarios', '0002_security_and_recovery_tokens'),
    ]

    operations = [
        migrations.CreateModel(
            name='Alarma',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('mensaje', models.CharField(max_length=250)),
                ('estado', models.CharField(choices=[('activa', 'Activa'), ('atendida', 'Atendida')], db_index=True, default='activa', max_length=10)),
                ('fecha_hora', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('fecha_atencion', models.DateTimeField(blank=True, null=True)),
                ('atendida_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='alarmas_atendidas', to='usuarios.usuario')),
                ('inspeccion', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='alarmas', to='contenido.inspeccion')),
            ],
            options={'ordering': ['-fecha_hora']},
        ),
        migrations.CreateModel(
            name='RegistroAuditoria',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('entidad', models.CharField(max_length=60)),
                ('objeto_id', models.CharField(blank=True, max_length=40)),
                ('accion', models.CharField(max_length=40)),
                ('valor_anterior', models.TextField(blank=True)),
                ('valor_nuevo', models.TextField(blank=True)),
                ('fecha_hora', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('usuario', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='acciones_auditadas', to='usuarios.usuario')),
            ],
            options={'ordering': ['-fecha_hora']},
        ),
        migrations.RunPython(crear_alarmas_rechazadas, migrations.RunPython.noop),
    ]
