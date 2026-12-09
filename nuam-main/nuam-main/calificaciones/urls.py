from django.urls import path

from . import views

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("login", views.login, name="login"),
    path("logout", views.logout, name="logout"),
    path("mantenedor", views.mantenedor, name="mantenedor"),
    path("calificaciones/nueva", views.nueva_calificacion, name="nueva_calificacion"),
    path("calificaciones/<int:id>/editar", views.editar_calificacion, name="editar_calificacion"),
    path("calificaciones/<int:id>/eliminar", views.eliminar_calificacion, name="eliminar_calificacion"),
    path("api/calcular", views.api_calcular, name="api_calcular"),
    path("carga-masiva", views.carga_masiva, name="carga_masiva"),
    path("carga-masiva/formato", views.formato_carga, name="formato_carga"),
    path("log", views.ver_log, name="ver_log"),
]
