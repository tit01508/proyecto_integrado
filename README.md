# proyecto_integrado

Proyecto de Aceros AZA · Prototipo Django

Prototipo académico para centralizar inspecciones de ángulo en producción. Implementa los flujos principales de los casos de uso: autenticación y permisos por rol, monitoreo del lote activo, captura simulada de inspecciones con evaluación por tolerancia, historial filtrable y exportable, trazabilidad, dashboard y administración de recetas, lotes y usuarios.

Los registros precargados son ficticios y solo sirven para demostración. La API de captura está preparada para recibir resultados simulados, pero todavía no está conectada al sistema de visión de la planta. La recuperación de contraseña está implementada; en modo desarrollo el enlace se imprime en la consola y para enviar correos reales se debe configurar SMTP.

## Pruebas automatizadas

Ejecuta las comprobaciones con:

```powershell
python manage.py check
python manage.py test --settings=prototipo_aceros_aza.test_settings
```

La configuración `test_settings` usa SQLite en memoria y aplica las migraciones en una base aislada. Las pruebas no escriben en MySQL ni en Supabase. La suite cubre actualmente la lectura de resultados recuperados, el modo `dry-run`, reglas de recetas, validación de ángulos, registro de inspecciones, operador y batch, plantilla del historial, exportación CSV y escala de tendencia. No sustituye las pruebas manuales de todos los casos de uso ni las pruebas de carga y estrés.

El prototipo puede ejecutarse localmente con MySQL o conectarse a PostgreSQL en Supabase mediante `DATABASE_URL`. La conexión con el sistema de captura de planta aún está pendiente.

## Requisitos

- Python 3.10 o superior
- Django 4.2

## Ejecución local con MySQL (Windows PowerShell)

La configuración actual de Django usa MySQL en `127.0.0.1:3306`, con la base de datos `aceros_aza`. Antes de ejecutar los comandos, inicia MySQL y crea esa base de datos desde phpMyAdmin o con otra herramienta de MySQL.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py cargar_demo_aza
python manage.py runserver
```

Abre http://127.0.0.1:8000/.

Para usar XAMPP, inicia **MySQL** desde XAMPP Control Panel y crea la base `aceros_aza` en phpMyAdmin. Django guarda las inspecciones en `contenido_inspeccion`, relacionadas con sus lotes, batches y recetas, y usa las demás tablas `contenido_*`, `usuarios_usuario` y `django_*`. No se copian registros a tablas legacy. La conexión de ejemplo usa el usuario `root` sin contraseña; si tu instalación tiene otra configuración, define las variables `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` y `DB_NAME` antes de ejecutar las migraciones.

## Conectar a Supabase (PostgreSQL)

En Supabase, abre **Project Settings → Database** y usa el **Session pooler** si tu equipo/red no tiene acceso IPv6. Django necesita la contraseña de la base de datos; no uses la clave `anon` ni la `service_role`.

La configuración local se guarda una sola vez en el archivo `.env` de la raíz del proyecto. Completa `SUPABASE_DB_PASSWORD` con la contraseña actual de PostgreSQL. El proyecto codifica automáticamente los caracteres especiales de la contraseña y carga estas variables cada vez que inicia Django. El archivo `.env` está excluido de Git.

```powershell
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Con `SUPABASE_DB_PASSWORD` configurada, Django usa PostgreSQL con SSL y deja de conectarse al MySQL local. `migrate` crea el esquema en Supabase; no copia automáticamente los registros que ya existan en SQLite o MySQL. Para desplegar la aplicación, configura `DATABASE_URL` como variable secreta del servicio de alojamiento y define también `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS` y `DJANGO_DEBUG=false`. No subas credenciales a Git.

Usa `python manage.py migrate` para crear y actualizar el esquema. `aza_control_transfer.sql` es una exportación anterior al modelo actual y no debe usarse como esquema inicial.

Los turnos del prototipo se configuran en `AZA_TURNOS` dentro de `prototipo_aceros_aza/settings.py` (referencia inicial: 06:00–14:00, 14:00–22:00 y 22:00–06:00). Confirma estos horarios con la planta antes de usar datos reales. El correo de recuperación se imprime en la consola en modo desarrollo; para otros entornos configura las variables `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` y `DEFAULT_FROM_EMAIL`.

## Desplegar en Render

El proyecto incluye `render.yaml` y `build.sh` para crear el servicio web desde un repositorio Git conectado a Render. Al crear el Blueprint, Render solicitará el secreto `DATABASE_URL`: ingresa ahí la URI PostgreSQL de Supabase (pooler de sesión, puerto 5432). No agregues esa URI ni la contraseña a Git. El Blueprint genera `DJANGO_SECRET_KEY` y `AZA_CAPTURE_TOKEN`; Render entrega el dominio de la aplicación y Django lo acepta automáticamente. El build instala dependencias, recopila archivos estáticos y aplica migraciones antes de iniciar Gunicorn.

Para desplegar, sube el proyecto a un repositorio Git, elige **New Blueprint Instance** en Render y conecta ese repositorio. Revisa los logs del build y abre la ruta `/login/` del dominio asignado para comprobar que el servicio responde. Si usas un dominio personalizado, agrega su host a `DJANGO_ALLOWED_HOSTS` en las variables de entorno del servicio.


Para otros servicios de alojamiento, configura `DJANGO_DEBUG=false`, `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, `DATABASE_URL` y `AZA_CAPTURE_TOKEN` en sus variables de entorno. En Render, esos valores se manejan desde el Blueprint y su panel de servicio. El modo de producción requiere HTTPS.
## Accesos de demostración

| Rol | Correo | Contraseña |
| --- | --- | --- |
| Administrador | admin@aza.cl | AzaDemo2026! |
| Supervisor | supervisor@aza.cl | 
 |
| Operador | operador@aza.cl | AzaDemo2026! |

El comando `cargar_demo_aza` es idempotente: crea los roles, cuentas, receta, lote y un pequeño conjunto de inspecciones solo cuando aún no existen. Las cuentas de demostración mantienen la contraseña indicada en la tabla. Al crear usuarios desde la aplicación, el administrador define y confirma la contraseña; al editar uno, puede dejar los campos vacíos para conservarla o completarlos para cambiarla. Las contraseñas se almacenan con hash y no se pueden consultar después. Cambia las credenciales de demostración antes de cualquier despliegue.

## Reglas implementadas

- Si el lote tiene receta, el ángulo se aprueba cuando está dentro de los límites inclusivos; fuera de ellos queda rechazado.
- El prototipo incluye una ruta `POST /api/v1/inspecciones/` que acepta JSON con `lote` y `angulo` (opcionales: `batch`, `observacion`, `fecha_hora`) y responde con el estado calculado. Esta ruta aún no está conectada al sistema de visión ni a otro servicio externo. Envía el token como `Authorization: Bearer <token>`; en desarrollo se usa `demo-aza-api-token`. En un despliegue, configura un token propio mediante la variable de entorno `AZA_CAPTURE_TOKEN` y sirve la API únicamente por HTTPS.
- El resultado se evalúa con la receta activa del lote; el campo `receta` recibido por API es informativo. El ángulo debe estar entre 0° y 360°.
- Sin receta, la inspección queda marcada como “Sin receta”. Los límites usados se guardan junto a cada inspección para conservar el contexto histórico.
- Operadores ven el estado de línea y el historial de su turno; supervisores consultan el dashboard, el historial completo con filtros, la trazabilidad y los reportes; administradores también gestionan usuarios, recetas y lotes y consultan la auditoría.
- El administrador puede configurar desde **Administración → Seguridad** los intentos y duración del bloqueo por cuenta y los límites de solicitudes por IP. Valor inicial para todos los usuarios: 3 intentos y 20 segundos; IP, 60 solicitudes en 15 minutos y bloqueo de 15 minutos. El supervisor puede consultar las cuentas de operadores y desbloquearlas desde **Supervisión → Operadores**. La recuperación de contraseña usa enlaces de un solo uso que vencen a los 30 minutos.
- La aplicación muestra su versión, autoría y datos generales en el pie de página y en **Acerca de**. La versión se configura con la variable APP_VERSION; el equipo se identifica como “Equipo de desarrollo · Proyecto Integrado”.
- Los límites de receta se validan y no se permite mínimo mayor o igual al máximo.
- La exportación de historial genera CSV con los mismos filtros recibidos.

## Datos de carga

El informe de Aceros AZA no establece un volumen real por lote o turno. La cantidad de registros de demostración no representa producción real ni una estimación de carga.

Ejemplo de carga para la API:

```json
{"lote":"AZA-2026-001","batch":"B-006","angulo":16.25,"observacion":"Registro simulado"}
```

En PowerShell, el ejemplo se puede enviar así:

```powershell
$headers = @{ Authorization = "Bearer demo-aza-api-token" }
$body = '{"lote":"AZA-2026-001","batch":"B-006","angulo":16.25,"observacion":"Registro simulado"}'
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/inspecciones/" -Headers $headers -ContentType "application/json" -Body $body
```

Al entrar al dashboard, la aplicación busca automáticamente archivos `metricas.json` en
`RECUPERADO_RESULTADOS_ANALISIS_SALIDA_ROLLO/RESULTADOS_ANALISIS_SALIDA_ROLLO` y carga
los resultados válidos en el lote que esté en curso. Los resultados ya cargados se omiten
al volver a entrar, para evitar duplicados. Si no hay un lote en curso, la carga queda
pendiente hasta que se active uno.

La carga manual sigue disponible para probar la API con una muestra de hasta 20 archivos:

```powershell
python manage.py enviar_resultados_recuperados --lote AZA-2026-001
```

Puedes revisar el lote sin guardar datos usando `--dry-run`, limitar la muestra con
`--limit 10` o filtrar una fecha con `--fecha 2026-07-14`. El comando no evalúa el
resultado: la API aplica la receta activa, guarda la inspección y registra el evento.
