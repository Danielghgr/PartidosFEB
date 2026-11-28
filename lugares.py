"""
Sedes (pabellones): normalización de municipios y geolocalización.

- limpiar_localidad: 'Rozas de Madrid, Las (Madrid)' -> ('Las Rozas de Madrid', 'Madrid')
- actualizar_sedes:  crea la tabla `sedes` y enlaza cada partido con su sede y municipio
- geolocalizar:      coordenadas (Nominatim/OpenStreetMap) solo para las provincias de config,
                     con caché en la propia BD y correcciones manuales en un CSV
"""
import csv
import io
import re
from urllib.parse import quote
import time
import unicodedata

import requests

import config

ARTICULOS = r"El|La|Las|Los|Lo|A|O|As|Os|Els|Les|Es|Sa|Ses|L'|S'"
TIPOS_PISTA = r"PABELLON|PABELLÓN|PDVO\.? ?MPAL\.?|POLIDEPORTIVO|PISTA[^,]*|CIUDAD DEPORTIVA|CAMPO"


# ---------------------------------------------------------- normalización
def clave(txt):
    """Minúsculas, sin acentos ni puntuación: para comparar textos."""
    t = unicodedata.normalize("NFKD", txt or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def limpiar_localidad(txt):
    """'Coruña, A (A Coruña)' -> ('A Coruña', 'A Coruña'); 'Alicante/Alacant (Alicante)' -> ('Alicante', 'Alicante')."""
    txt = (txt or "").strip()
    m = re.match(r"^(.*?)\s*\(([^()]*)\)\s*$", txt)
    nombre, prov = (m.group(1).strip(), m.group(2).strip()) if m else (txt, "")
    nombre = nombre.split("/")[0].strip()                       # variante bilingüe: nos quedamos con la primera
    m2 = re.match(rf"^(.*),\s*({ARTICULOS})$", nombre)
    if m2:
        art = m2.group(2)
        nombre = f"{art}{'' if art.endswith(chr(39)) else ' '}{m2.group(1)}"
    return nombre, prov


def id_sede(pista, municipio, provincia):
    return f"{clave(pista)}|{clave(municipio)}|{clave(provincia)}"


def pista_para_busqueda(pista):
    """'ALFREDO ESPINIELLA, PABELLON' -> 'Pabellón Alfredo Espiniella' (mejor para el buscador)."""
    m = re.match(rf"^(.*),\s*({TIPOS_PISTA})\s*$", (pista or "").strip(), re.I)
    if m:
        return f"{m.group(2).title()} {m.group(1).title()}".replace("Pabellon", "Pabellón")
    return (pista or "").strip().title()


# ------------------------------------------------------------------ sedes
def actualizar_sedes(con, ahora):
    """Crea/actualiza `sedes` a partir de las fichas y enlaza partidos (sede_id, municipio)."""
    filas = con.execute(
        "SELECT DISTINCT pista, localidad, provincia FROM partidos WHERE pista IS NOT NULL AND pista != ''"
    ).fetchall()
    for r in filas:
        municipio, prov_loc = limpiar_localidad(r["localidad"])
        provincia = r["provincia"] or prov_loc
        sid = id_sede(r["pista"], municipio, provincia)
        con.execute(
            "INSERT INTO sedes (sede_id, pista, municipio, provincia, actualizado) VALUES (?,?,?,?,?) "
            "ON CONFLICT(sede_id) DO UPDATE SET pista=excluded.pista, municipio=excluded.municipio, "
            "provincia=excluded.provincia",
            (sid, r["pista"], municipio, provincia, ahora))
        con.execute("UPDATE partidos SET sede_id=?, municipio=? WHERE pista=? AND localidad=?",
                    (sid, municipio, r["pista"], r["localidad"]))
    con.commit()
    return len(filas)


def _leer_csv_manual(ruta):
    """Lee el CSV detectando ';' (Excel en español) o ','."""
    texto = ruta.read_text(encoding="utf-8-sig")
    cabecera = texto.splitlines()[0] if texto.strip() else ""
    delim = ";" if cabecera.count(";") > cabecera.count(",") else ","
    return list(csv.DictReader(io.StringIO(texto), delimiter=delim))


def _coordenadas(fila):
    """(lat, lon) desde columnas lat/lon o desde 'coordenadas' (se admite lo que copia Google Maps)."""
    lat, lon = (fila.get("lat") or "").strip(), (fila.get("lon") or "").strip()
    if lat and lon:
        numeros = [lat, lon]
    else:
        numeros = re.findall(r"-?\d+(?:[.,]\d+)?", fila.get("coordenadas") or "")
    if len(numeros) != 2:
        return None
    try:
        la, lo = (float(n.replace(",", ".")) for n in numeros)
    except ValueError:
        return None
    return (la, lo) if 27 <= la <= 44 and -19 <= lo <= 5 else None   # España, incl. Canarias y Baleares


def aplicar_manuales(con):
    """Coordenadas corregidas a mano (data/lugares_manual.csv). Las filas sin coordenadas se ignoran."""
    ruta = config.ARCHIVO_LUGARES_MANUAL
    if not ruta.exists():
        return 0
    n = 0
    sedes = con.execute("SELECT sede_id, pista, municipio FROM sedes").fetchall()
    for fila in _leer_csv_manual(ruta):
        coords = _coordenadas(fila)
        if not coords:
            continue
        pista_k, mun_k = clave(fila.get("pista")), clave(fila.get("municipio"))
        for sd in sedes:
            if clave(sd["pista"]) == pista_k and (not mun_k or clave(sd["municipio"]) == mun_k):
                con.execute("UPDATE sedes SET lat=?, lon=?, precision='manual' WHERE sede_id=?",
                            (coords[0], coords[1], sd["sede_id"]))
                n += 1
    con.commit()
    return n


def plantilla_revision(con, ruta, provincias=None):
    """Escribe un CSV con las sedes a revisar (primero las de menor precisión), con enlaces a Google Maps.
    Se rellena la columna 'coordenadas' solo en las que estén mal. No sobrescribe un archivo existente."""
    if ruta.exists():
        return False
    provincias = provincias or config.PROVINCIAS_GEOLOCALIZAR
    marcas = ",".join("?" * len(provincias))
    sedes = con.execute(
        f"SELECT pista, municipio, lat, lon, precision FROM sedes WHERE provincia IN ({marcas}) "
        f"ORDER BY CASE precision WHEN 'municipio' THEN 0 WHEN 'ninguna' THEN 0 WHEN 'pabellon' THEN 1 ELSE 2 END, "
        f"municipio, pista", provincias).fetchall()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with open(ruta, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["pista", "municipio", "precision_actual", "coordenadas_actuales", "ver_en_mapa",
                    "buscar_en_mapa", "coordenadas"])
        for s in sedes:
            actual = f"{s['lat']:.6f},{s['lon']:.6f}" if s["lat"] is not None else ""
            ver = f"https://www.google.com/maps?q={actual}" if actual else ""
            buscar = "https://www.google.com/maps/search/?api=1&query=" + quote(f"{s['pista']} {s['municipio']}")
            w.writerow([s["pista"], s["municipio"], s["precision"] or "", actual, ver, buscar, ""])
    return True


# ---------------------------------------------------------- geolocalización
def consultar_nominatim(consulta):
    """(lat, lon) del primer resultado, o None si no hay. Lanza excepción si falla la red."""
    time.sleep(config.NOMINATIM_PAUSA)
    r = requests.get(config.NOMINATIM_URL, timeout=30,
                     params={"q": consulta, "format": "jsonv2", "limit": 1, "countrycodes": "es"},
                     headers={"User-Agent": config.USER_AGENT})
    r.raise_for_status()
    datos = r.json()
    return (float(datos[0]["lat"]), float(datos[0]["lon"])) if datos else None


def _dentro_de_madrid(lat, lon):
    b = config.BBOX_MADRID
    return b["lat"][0] <= lat <= b["lat"][1] and b["lon"][0] <= lon <= b["lon"][1]


def geolocalizar(con, ahora):
    """Geolocaliza las sedes pendientes de las provincias configuradas. Devuelve (hechas, fallidas)."""
    if not config.GEOLOCALIZAR:
        return 0, 0
    marcas = ",".join("?" * len(config.PROVINCIAS_GEOLOCALIZAR))
    pendientes = con.execute(
        f"SELECT sede_id, pista, municipio, provincia FROM sedes WHERE precision IS NULL "
        f"AND provincia IN ({marcas}) ORDER BY provincia, municipio", config.PROVINCIAS_GEOLOCALIZAR).fetchall()
    hechas = fallidas = 0
    for s in pendientes:
        zona = f"{s['municipio']}, Comunidad de Madrid, España"
        intentos = [(f"{pista_para_busqueda(s['pista'])}, {zona}", "pabellon"),
                    (f"{s['pista'].title()}, {zona}", "pabellon"),
                    (zona, "municipio")]
        resultado = None
        try:
            for consulta, precision in intentos:
                coords = consultar_nominatim(consulta)
                if coords and _dentro_de_madrid(*coords):
                    resultado = (*coords, precision)
                    break
        except Exception as e:  # red caída: se deja pendiente para la próxima ejecución
            print(f"  geolocalización de '{s['pista']}': {e}")
            fallidas += 1
            continue
        if resultado:
            con.execute("UPDATE sedes SET lat=?, lon=?, precision=?, actualizado=? WHERE sede_id=?",
                        (resultado[0], resultado[1], resultado[2], ahora, s["sede_id"]))
            hechas += 1
        else:
            con.execute("UPDATE sedes SET precision='ninguna', actualizado=? WHERE sede_id=?", (ahora, s["sede_id"]))
            fallidas += 1
        con.commit()
    return hechas, fallidas
