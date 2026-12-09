import datetime

import django.db.models.deletion
from django.db import migrations, models

NUMEROS = range(8, 38)


class Migration(migrations.Migration):

    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="Usuario",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("nombre", models.CharField(max_length=100)),
                ("correo", models.CharField(max_length=120, unique=True)),
                ("password_hash", models.CharField(max_length=255)),
                ("rol", models.CharField(default="corredor", max_length=20)),
                ("intentos_fallidos", models.IntegerField(default=0)),
                ("bloqueado_hasta", models.DateTimeField(blank=True, null=True)),
            ],
            options={"db_table": "usuarios"},
        ),
        migrations.CreateModel(
            name="Calificacion",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("mercado", models.CharField(max_length=30)),
                ("instrumento", models.CharField(max_length=60)),
                ("ejercicio", models.IntegerField()),
                ("secuencia_evento", models.IntegerField()),
                ("dividendo", models.FloatField(default=0)),
                ("fecha_pago", models.DateField()),
                ("valor_historico", models.FloatField(default=0)),
                ("descripcion", models.CharField(blank=True, max_length=200, null=True)),
                ("isfut", models.BooleanField(default=False)),
                ("factor_actualizacion", models.FloatField(default=0)),
                ("origen", models.CharField(default="manual", max_length=20)),
                ("fecha_modificacion", models.DateTimeField(default=datetime.datetime.now)),
                ("usuario", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                              related_name="calificaciones", to="calificaciones.usuario")),
            ] + [(f"{tipo}_{n}", models.FloatField(default=0)) for n in NUMEROS for tipo in ("monto", "factor")],
            options={"db_table": "calificaciones"},
        ),
        migrations.CreateModel(
            name="LogAuditoria",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("fecha", models.DateTimeField(default=datetime.datetime.now)),
                ("usuario_nombre", models.CharField(blank=True, max_length=100, null=True)),
                ("accion", models.CharField(max_length=30)),
                ("detalle", models.CharField(blank=True, max_length=300, null=True)),
                ("ip", models.CharField(blank=True, max_length=45, null=True)),
                ("usuario", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                              to="calificaciones.usuario")),
            ],
            options={"db_table": "log_auditoria"},
        ),
        migrations.AddIndex(
            model_name="calificacion",
            index=models.Index(fields=["ejercicio", "mercado", "origen"], name="ix_calif_filtros"),
        ),
        migrations.AddConstraint(
            model_name="calificacion",
            constraint=models.UniqueConstraint(
                fields=("usuario", "mercado", "instrumento", "ejercicio", "secuencia_evento"),
                name="uq_calificacion"),
        ),
    ]
