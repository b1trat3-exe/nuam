"""Pruebas de las plantillas: el JavaScript debe quedar dentro de sus etiquetas <script>.

Error que previenen: json_script de Django genera su propia etiqueta <script>; si se escribe dentro de
otro <script>, el navegador cierra el de afuera antes de tiempo y el código se muestra como texto en la
página (el botón Calcular y el cambio de modo dejan de funcionar). Las pruebas con el cliente de Django
no ejecutan JavaScript, por eso este error pasaba desapercibido."""
import re

import pytest

pytestmark = pytest.mark.django_db

SCRIPT = re.compile(r"<script[^>]*>(.*?)</script>", re.S)


@pytest.mark.parametrize("url", ["/calificaciones/nueva", "/mantenedor", "/carga-masiva", "/log"])
def test_ningun_script_anidado_ni_codigo_suelto(admin, url):
    html = admin.get(url).content.decode()
    bloques = SCRIPT.findall(html)
    assert not any("<script" in b for b in bloques), "hay una etiqueta <script> dentro de otro <script>"
    fuera_de_scripts = SCRIPT.sub("", html)
    assert "function " not in fuera_de_scripts and "const " not in fuera_de_scripts, \
        "hay código JavaScript escrito como texto en la página"


def test_el_formulario_define_sus_funciones_dentro_de_un_script(admin):
    bloques = SCRIPT.findall(admin.get("/calificaciones/nueva").content.decode())
    assert any("function calcular" in b and "function cambiarModo" in b and "function sumar" in b for b in bloques)
