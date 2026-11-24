from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('contenido', '0005_batch_entity'),
    ]

    operations = [
        migrations.AddIndex(
            model_name='inspeccion',
            index=models.Index(fields=['lote', '-fecha_hora'], name='insp_lote_fecha_idx'),
        ),
        migrations.AddIndex(
            model_name='evento',
            index=models.Index(fields=['lote', 'fecha_hora'], name='evento_lote_fecha_idx'),
        ),
    ]
