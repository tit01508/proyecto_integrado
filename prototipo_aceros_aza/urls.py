from django.contrib import admin
from django.urls import path
from usuarios import views as auth_views
from contenido import views

urlpatterns = [
    path('admin/', admin.site.urls), path('', views.home, name='inicio'),
    path('login/', auth_views.login_view, name='login'), path('logout/', auth_views.logout_view, name='logout'),
    path('recuperar/', auth_views.recuperar_password, name='recuperar'),
    path('restablecer/<uidb64>/<token>/', auth_views.restablecer_password, name='restablecer'),
    path('dashboard/', views.dashboard, name='dashboard'), path('inspecciones/', views.historial, name='historial'),
    path('inspecciones/nueva/', views.nueva_inspeccion, name='inspeccion_nueva'), path('inspecciones/<int:pk>/estado/', views.inspeccion_cambiar_estado, name='inspeccion_cambiar_estado'), path('inspecciones/exportar/', views.exportar, name='exportar'),
    path('auditoria/', views.auditoria_lista, name='auditoria'),
    path('api/v1/inspecciones/', views.recibir_inspeccion_api, name='api_inspecciones'),
    path('trazabilidad/', views.trazabilidad, name='trazabilidad'),
    path('resultados/<str:batch_numero>/imagen/', views.resultado_imagen, name='resultado_imagen'),
    path('recetas/', views.recetas, name='recetas'), path('recetas/nueva/', views.receta_nueva, name='receta_nueva'),
    path('recetas/<int:pk>/editar/', views.receta_editar, name='receta_editar'), path('recetas/<int:pk>/desactivar/', views.receta_borrar, name='receta_borrar'),
    path('lotes/', views.lotes, name='lotes'), path('lotes/nuevo/', views.lote_nuevo, name='lote_nuevo'),
    path('lotes/<int:pk>/editar/', views.lote_editar, name='lote_editar'), path('lotes/<int:pk>/cerrar/', views.lote_cerrar, name='lote_cerrar'),
    path('usuarios/', views.usuarios, name='usuarios'), path('usuarios/nuevo/', views.usuario_nuevo, name='usuario_nuevo'), path('usuarios/<int:pk>/editar/', views.usuario_editar, name='usuario_editar'), path('usuarios/<int:pk>/estado/', views.usuario_toggle, name='usuario_toggle'),
    path('usuarios/<int:pk>/desbloquear/', views.usuario_desbloquear, name='usuario_desbloquear'),
    path('seguridad/', views.seguridad, name='seguridad'), path('acerca/', views.acerca, name='acerca'),
]
