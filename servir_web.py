"""
Arranca un servidor local para ver la web y abre el navegador. Para detenerlo, pulsa Stop en PyCharm.
Antes hay que haber ejecutado actualizar.py y exportar.py (crean web/data/partidos.json).
"""
import functools
import http.server
import socketserver
import threading
import webbrowser

import config

DIR_WEB = config.RAIZ / "web"
PUERTO = 8000


class Manejador(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")   # en desarrollo, nunca servir versiones antiguas
        super().end_headers()


if not (DIR_WEB / "data" / "partidos.json").exists():
    print("AVISO: no existe web/data/partidos.json -> la web saldrá sin datos.\n"
          "       Ejecuta antes actualizar.py y después exportar.py.")

socketserver.TCPServer.allow_reuse_address = True
with socketserver.TCPServer(("", PUERTO), functools.partial(Manejador, directory=str(DIR_WEB))) as httpd:
    url = f"http://localhost:{PUERTO}"
    print(f"Web en {url}   (Stop para detener)")
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    httpd.serve_forever()
