"""
Configuración del scraper. Es el único archivo que hace falta editar.

MODO de ejecución (también se puede fijar con la variable de entorno FEB_MODO):
  "prueba"   -> 1 competición, 1 grupo, 3 jornadas cercanas, 5 fichas. Usa data/feb_prueba.sqlite.
                EJECÚTALO PRIMERO para comprobar que todo funciona.
  "rapido"   -> solo jornadas con fecha cercana a hoy + fichas de los próximos días.
                Pensado para ejecutarse varias veces al día.
  "completo" -> todas las jornadas de todos los grupos. Una vez al día.
"""
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
DIR_DATOS = RAIZ / "data"

MODO = os.environ.get("FEB_MODO", "prueba")

# Pon aquí un correo de contacto: es buena práctica identificarse ante el servidor.
USER_AGENT = os.environ.get("FEB_USER_AGENT") or "feb-partidos/0.1 (proyecto personal; contacto: TU_CORREO@ejemplo.com)"
PAUSA = float(os.environ.get("FEB_PAUSA", "1.0"))   # segundos entre peticiones

URL_PARTIDO = "https://baloncestoenvivo.feb.es/partido/{id}"

# --- Competiciones --------------------------------------------------------
# "url" debe ser la página de resultados de la temporada ACTUAL. La de Tercera FEB
# está verificada; las demás usan el formato de los enlaces de la cabecera de la web.
# Si alguna da error, sustitúyela por la URL que te funcionó con MODO="inspect".
_BASE = "https://baloncestoenvivo.feb.es/resultados.aspx?g={g}&t=2026&nm={nm}"
COMPETICIONES = [
    {"id": 3,  "nombre": "Tercera FEB",
     "url": "https://baloncestoenvivo.feb.es/resultados/ligaeba/3/2026", "genero": "M"},
    {"id": 1,  "nombre": "Primera FEB",  "url": _BASE.format(g=1,  nm="primerafeb"),  "genero": "M"},
    {"id": 2,  "nombre": "Segunda FEB",  "url": _BASE.format(g=2,  nm="segundafeb"),  "genero": "M"},
    {"id": 4,  "nombre": "LF Endesa",    "url": _BASE.format(g=4,  nm="lfendesa"),    "genero": "F"},
    {"id": 9,  "nombre": "L.F.-2",       "url": _BASE.format(g=9,  nm="lf2"),         "genero": "F"},
    {"id": 67, "nombre": "LF Challenge", "url": _BASE.format(g=67, nm="lfchallenge"), "genero": "F"},
    {"id": 74, "nombre": "Liga U",       "url": _BASE.format(g=74, nm="ligau"),       "genero": "M"},
]

# --- Ventanas de tiempo ---------------------------------------------------
VENTANA_FICHAS_DIAS = 14     # se descarga la ficha (árbitros, pista) de partidos de los próximos N días
RAPIDO_DIAS_ATRAS = 8        # modo rápido: jornadas con fecha desde hoy-8 días...
RAPIDO_DIAS_ADELANTE = 15    # ...hasta hoy+15 días

# --- Límites del modo prueba ----------------------------------------------
PRUEBA_COMPETICIONES = 1
PRUEBA_GRUPOS = 1
PRUEBA_JORNADAS = 3
PRUEBA_FICHAS = 5

# --- Control de calidad ---------------------------------------------------
# Si el número de partidos leídos cae por debajo de este % respecto a la última
# ejecución correcta del mismo modo, se considera una anomalía (código de salida 1).
UMBRAL_ANOMALIA = 0.80

# --- Sedes y geolocalización ------------------------------------------------
GEOLOCALIZAR = True                  # geolocaliza pabellones con Nominatim (OpenStreetMap)
PROVINCIAS_GEOLOCALIZAR = ["Madrid"] # solo se geolocalizan sedes de estas provincias
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
NOMINATIM_PAUSA = 1.2                # la política de uso exige como máximo 1 petición por segundo
# Rectángulo de la Comunidad de Madrid: se descartan resultados fuera de él
BBOX_MADRID = {"lat": (39.88, 41.17), "lon": (-4.58, -3.05)}
# Correcciones manuales (CSV con columnas: pista,municipio,lat,lon). Tienen prioridad.
ARCHIVO_LUGARES_MANUAL = DIR_DATOS / "lugares_manual.csv"

# --- Exportación para la web ---------------------------------------------------
DIR_EXPORT = RAIZ / "web" / "data"   # la web lee los JSON de aquí
EXPORT_DIAS = 30            # se exportan los partidos programados de los próximos N días
EXPORT_ULTIMOS = 5          # últimos resultados de cada equipo

# --- Geolocalización de municipios (provincias fuera de PROVINCIAS_GEOLOCALIZAR) -------------
# Las provincias de PROVINCIAS_GEOLOCALIZAR (Madrid) tienen coordenadas de cada pabellón.
# El resto de sedes apuntan al centro de su municipio (precisión "municipio").
GEOLOCALIZAR_MUNICIPIOS = True
BBOX_ESPANA = {"lat": (27.4, 44.0), "lon": (-18.6, 5.0)}      # incluye Canarias, Baleares, Ceuta y Melilla
ARCHIVO_MUNICIPIOS_MANUAL = DIR_DATOS / "municipios_manual.csv"
UMBRAL_ATIPICO_KM = 300     # aviso si un municipio queda a más de N km de la mediana de su provincia
