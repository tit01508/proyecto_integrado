from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


def migrar_batches(apps, schema_editor):
    Batch = apps.get_model('contenido', 'Batch')
    Inspeccion = apps.get_model('contenido', 'Inspeccion')
    siguientes = {}
    for inspeccion in Inspeccion.objects.all().iterator():
        numero = (inspeccion.batch_codigo or '').strip()
        if not numero:
            siguiente = siguientes.get(inspeccion.lote_id, 1)
            numero = f'B-{siguiente:03d}'
            while Batch.objects.filter(lote_id=inspeccion.lote_id, numero=numero).exists():
                siguiente += 1
                numero = f'B-{siguiente:03d}'
            siguientes[inspeccion.lote_id] = siguiente + 1
        batch, _ = Batch.objects.get_or_create(
            lote_id=inspeccion.lote_id,
            numero=numero,
            defaults={'fecha_hora_trigger': inspeccion.fecha_hora},
        )
        inspeccion.batch_id = batch.pk
        inspeccion.save(update_fields=['batch'])


class Migration(migrations.Migration):

    dependencies = [('contenido', '0004_alarma_registroauditoria')]

    operations = [
        migrations.CreateModel(
            name='Batch',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('numero', models.CharField(max_length=50)),
                ('fecha_hora_trigger', models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ('lote', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='batches', to='contenido.lote')),
            ],
            options={'ordering': ['fecha_hora_trigger', 'numero']},
        ),
        migrations.AddConstraint(
            model_name='batch',
            constraint=models.UniqueConstraint(fields=('lote', 'numero'), name='unique_batch_numero_lote'),
        ),
        migrations.RenameField(
            model_name='inspeccion', old_name='batch', new_name='batch_codigo',
        ),
        migrations.AddField(
            model_name='inspeccion', name='batch',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='inspecciones', to='contenido.batch'),
        ),
        migrations.RunPython(migrar_batches, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='inspeccion', name='batch',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='inspecciones', to='contenido.batch'),
        ),
        migrations.RemoveField(
            model_name='inspeccion', name='batch_codigo',
        ),
    ]
