from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import timedelta
from decimal import Decimal
from contenido.models import Batch, Evento, Perfil, Receta, Lote, Inspeccion
from usuarios.models import Usuario

class Command(BaseCommand):
    help = 'Carga roles y datos de demostración académica para Prototipo Aceros AZA.'

    def handle(self, *args, **options):
        roles = {}
        for slug, nombre in [('administrador','Administrador'),('supervisor','Supervisor'),('operador','Operador')]:
            roles[slug], _ = Perfil.objects.get_or_create(slug=slug, defaults={'nombre':nombre,'descripcion':f'Rol {nombre.lower()} del sistema.'})
        for email, nombre, slug in [('admin@aza.cl','Administrador AZA','administrador'),('supervisor@aza.cl','Camila Supervisor','supervisor'),('operador@aza.cl','Diego Operador','operador')]:
            user, _ = Usuario.objects.get_or_create(email=email, defaults={'nombre':nombre,'perfil':roles[slug]})
            user.nombre=nombre; user.perfil=roles[slug]; user.activo=True; user.requiere_definir_password=False; user.set_password('AzaDemo2026!'); user.save()
        receta, _ = Receta.objects.get_or_create(nombre='Alambrón 8 mm', defaults={'espesor':Decimal('8.000'),'material':'Acero SAE 1006','limite_min':Decimal('12.000'),'limite_max':Decimal('18.000'),'activa':True})
        lote, _ = Lote.objects.get_or_create(codigo='AZA-2026-001', defaults={'receta':receta,'estado':'en_curso','observacion':'Lote de demostración; datos ficticios.'})
        operador=Usuario.objects.get(email='operador@aza.cl')
        if not lote.inspecciones.exists():
            for idx, angulo in enumerate(['14.250','15.100','19.200','13.850','16.420']):
                valor=Decimal(angulo); estado='aprobado' if receta.limite_min <= valor <= receta.limite_max else 'rechazado'
                batch, _ = Batch.objects.get_or_create(
                    lote=lote,numero=f'B-{idx+1:03}',
                    defaults={'fecha_hora_trigger': timezone.now() - timedelta(minutes=idx * 5)},
                )
                item = Inspeccion.objects.create(lote=lote,receta=receta,operador=operador,batch=batch,angulo=valor,
                  limite_min=receta.limite_min,limite_max=receta.limite_max,estado=estado,
                  observacion='Dato simulado para prototipo académico.')
                Evento.objects.create(lote=lote,usuario=operador,descripcion=f'Inspección demo {item.batch} recibida: {estado}')
        self.stdout.write(self.style.SUCCESS('Demo lista. Cuentas: admin@aza.cl, supervisor@aza.cl, operador@aza.cl · Contraseña: AzaDemo2026!'))
