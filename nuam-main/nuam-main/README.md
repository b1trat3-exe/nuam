# calificaciones-tributarias-nuam (Django + MySQL)

Migración de la versión Flask/MariaDB a Django/MySQL. Mismas URLs, mismas pantallas, mismas reglas de negocio.

## Puesta en marcha

```bash
python -m venv venv && source venv/bin/activate      # en Windows: venv\Scripts\activate
pip install -r requirements.txt

# MySQL (la misma variable DATABASE_URL de la versión Flask sirve tal cual)
export DATABASE_URL="mysql+pymysql://usuario:clave@localhost:3306/nuam"
export SECRET_KEY="una-clave-larga-y-secreta"        # OBLIGATORIA (ver más abajo)

python manage.py migrate        # crea las tablas y los dos usuarios iniciales
python manage.py runserver
```

Sin `DATABASE_URL` usa SQLite (`nuam.db`), igual que antes.

Usuarios iniciales: `admin@nuam.cl` / `Admin1234` y `corredor1@nuam.cl` / `Corredor1234`.

## Variables de entorno

| Variable | Uso |
|---|---|
| `DATABASE_URL` | `mysql://...` o `mysql+pymysql://...` (MySQL/MariaDB) o `sqlite:///nuam.db` |
| `SECRET_KEY` | Clave de firma de sesión y CSRF. **Obligatoria** salvo con `DEBUG=1` (desarrollo) o al correr `pytest`; sin ella la aplicación no arranca |
| `COOKIE_SECURE` | `1` al servir por HTTPS |
| `LOG_DIR` | Carpeta de `auditoria.jsonl` (por defecto `datos/`) |
| `DEBUG` | `1` solo en desarrollo |
| `ALLOWED_HOSTS` | Hosts separados por coma (por defecto `localhost,127.0.0.1`); en AWS incluir la IP elástica |
| `RATE_LIMIT_MAX` | Máximo de solicitudes por IP en la ventana (por defecto 300; `0` lo desactiva) |
| `RATE_LIMIT_VENTANA` | Ventana del límite, en segundos (por defecto 60) |

## Carga masiva (CSV)

Desde el mantenedor: **Carga masiva** → elegir archivo → revisar → confirmar. Reglas:

- Separador `;` o `,`; hasta 1000 filas y 512 KB; decimales con punto o coma.
- Columnas obligatorias: `Ejercicio, Mercado, Instrumento, Fecha, Secuencia` y `Factor 8 … Factor 37`
  (o `Monto 8 … Monto 37`; en ese caso el sistema calcula los factores). Opcionales: `Numero de dividendo`,
  `Tipo sociedad` (A/C, se valida pero no se almacena), `Valor Historico`, `Factor actualizacion`, `Descripcion`, `ISFUT`.
- Mercado: `ACN`/`Acciones`, `CFI`, `FM`/`Fondos mutuos`. Fecha: `DD-MM-AAAA` o `AAAA-MM-DD`.
- Si ya existe una calificación con el mismo mercado, instrumento, ejercicio y secuencia de evento (del mismo
  usuario) se **actualiza** (origen `archivo`); si no, se **agrega**. Cada fila pasa por las mismas validaciones del
  ingreso manual. Si una sola fila tiene error no se guarda nada.
- El botón *Descargar formato esperado* entrega un CSV de ejemplo. Todo queda en el log de auditoría (`CARGA_MASIVA`).

## Producción

```bash
gunicorn config.wsgi
```

## Pruebas

```bash
pytest
```
