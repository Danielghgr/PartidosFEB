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
    """(lat, lon, nombre_encontrado) del primer resultado, o None si no hay. Lanza excepción si falla la red."""
    time.sleep(config.NOMINATIM_PAUSA)
    r = requests.get(config.NOMINATIM_URL, timeout=30,
                     params={"q": consulta, "format": "jsonv2", "limit": 1, "countrycodes": "es"},
                     headers={"User-Agent": config.USER_AGENT})
    r.raise_for_status()
    datos = r.json()
    return (float(datos[0]["lat"]), float(datos[0]["lon"]), datos[0].get("display_name", "")) if datos else None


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
                    resultado = (coords[0], coords[1], precision)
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


# ===================================================================== municipios (fuera de Madrid)
def _dentro_de_espana(lat, lon):
    b = config.BBOX_ESPANA
    return b["lat"][0] <= lat <= b["lat"][1] and b["lon"][0] <= lon <= b["lon"][1]


def _clave_municipio(municipio, provincia):
    return f"{clave(municipio)}|{clave(provincia)}"


def _provincias_pabellon_sql():
    marcas = ",".join("?" * len(config.PROVINCIAS_GEOLOCALIZAR))
    return marcas, list(config.PROVINCIAS_GEOLOCALIZAR)


def aplicar_manuales_municipios(con, ahora):
    """data/municipios_manual.csv (municipio;provincia;coordenadas). Tiene prioridad sobre el buscador."""
    ruta = config.ARCHIVO_MUNICIPIOS_MANUAL
    if not ruta.exists():
        return 0
    n = 0
    for fila in _leer_csv_manual(ruta):
        coords = _coordenadas(fila)
        municipio, provincia = (fila.get("municipio") or "").strip(), (fila.get("provincia") or "").strip()
        if not coords or not municipio:
            continue
        existentes = con.execute("SELECT clave, provincia FROM municipios_geo").fetchall()
        destino = [e["clave"] for e in existentes
                   if e["clave"].split("|")[0] == clave(municipio) and (not provincia or e["provincia"] == provincia)]
        if not destino and provincia:
            destino = [_clave_municipio(municipio, provincia)]
        for k in destino:
            con.execute(
                "INSERT INTO municipios_geo (clave, municipio, provincia, lat, lon, precision, encontrado, actualizado) "
                "VALUES (?,?,?,?,?, 'manual', 'manual', ?) ON CONFLICT(clave) DO UPDATE SET lat=excluded.lat, "
                "lon=excluded.lon, precision='manual', encontrado='manual', actualizado=excluded.actualizado",
                (k, municipio, provincia, coords[0], coords[1], ahora))
            n += 1
    con.commit()
    return n


def geolocalizar_municipios(con, ahora):
    """Busca (una sola vez por municipio) las coordenadas de los municipios de las sedes que no están en
    las provincias con precisión de pabellón. Devuelve (hechos, sin_resultado)."""
    if not config.GEOLOCALIZAR_MUNICIPIOS:
        return 0, 0
    marcas, params = _provincias_pabellon_sql()
    existentes = {r["clave"] for r in con.execute("SELECT clave FROM municipios_geo")}
    filas = con.execute(
        f"SELECT DISTINCT municipio, provincia FROM sedes WHERE municipio IS NOT NULL AND municipio != '' "
        f"AND provincia IS NOT NULL AND provincia NOT IN ({marcas}) ORDER BY provincia, municipio", params).fetchall()
    hechos = fallidos = 0
    for r in filas:
        k = _clave_municipio(r["municipio"], r["provincia"])
        if k in existentes:
            continue
        resultado = None
        try:
            for consulta in (f"{r['municipio']}, {r['provincia']}, España", f"{r['municipio']}, España"):
                res = consultar_nominatim(consulta)
                if res and _dentro_de_espana(res[0], res[1]):
                    resultado = (res[0], res[1], res[2] if len(res) > 2 else "")
                    break
        except Exception as e:   # red caída o límite de peticiones: queda pendiente para la próxima ejecución
            print(f"  geolocalización de {r['municipio']} ({r['provincia']}): {e}")
            fallidos += 1
            continue
        if resultado:
            con.execute("INSERT OR REPLACE INTO municipios_geo VALUES (?,?,?,?,?,?,?,?)",
                        (k, r["municipio"], r["provincia"], resultado[0], resultado[1], "municipio", resultado[2], ahora))
            hechos += 1
        else:
            con.execute("INSERT OR REPLACE INTO municipios_geo VALUES (?,?,?,?,?,?,?,?)",
                        (k, r["municipio"], r["provincia"], None, None, "ninguna", "", ahora))
            fallidos += 1
        con.commit()
    return hechos, fallidos


def propagar_municipios(con):
    """Copia las coordenadas del municipio a las sedes que no tienen otras mejores (manual o de pabellón)."""
    n = 0
    for m in con.execute("SELECT municipio, provincia, lat, lon FROM municipios_geo WHERE lat IS NOT NULL").fetchall():
        cur = con.execute(
            "UPDATE sedes SET lat=?, lon=?, precision='municipio' WHERE municipio=? AND provincia=? "
            "AND (precision IS NULL OR precision IN ('municipio', 'ninguna'))",
            (m["lat"], m["lon"], m["municipio"], m["provincia"]))
        n += cur.rowcount
    con.commit()
    return n


def detectar_atipicos(con, umbral_km=None):
    """Municipios muy lejos de la mediana de su provincia (típico de un homónimo mal resuelto)."""
    import statistics
    from math import asin, cos, radians, sin, sqrt
    umbral_km = umbral_km or config.UMBRAL_ATIPICO_KM

    def km(a, b):
        la1, lo1, la2, lo2 = map(radians, (a[0], a[1], b[0], b[1]))
        h = sin((la2 - la1) / 2) ** 2 + cos(la1) * cos(la2) * sin((lo2 - lo1) / 2) ** 2
        return 2 * 6371 * asin(sqrt(h))

    por_prov = {}
    for m in con.execute("SELECT municipio, provincia, lat, lon FROM municipios_geo WHERE lat IS NOT NULL"):
        por_prov.setdefault(m["provincia"], []).append(m)
    atipicos = {}
    for prov, ms in por_prov.items():
        if len(ms) < 4:
            continue
        mediana = (statistics.median(m["lat"] for m in ms), statistics.median(m["lon"] for m in ms))
        for m in ms:
            d = km(mediana, (m["lat"], m["lon"]))
            if d > umbral_km:
                atipicos[(m["municipio"], prov)] = round(d)
    return atipicos


def procesar_municipios(con, ahora):
    """Flujo completo: correcciones manuales -> buscador -> propagar a las sedes -> avisos."""
    manuales = aplicar_manuales_municipios(con, ahora)
    hechos, fallidos = geolocalizar_municipios(con, ahora)
    sedes = propagar_municipios(con)
    return {"manuales": manuales, "hechos": hechos, "fallidos": fallidos, "sedes": sedes,
            "atipicos": detectar_atipicos(con)}


def plantilla_municipios(con, ruta):
    """CSV con los municipios geolocalizados para revisar (primero los dudosos). No sobrescribe un archivo existente."""
    if ruta.exists():
        return False
    atipicos = detectar_atipicos(con)
    filas = con.execute("SELECT municipio, provincia, lat, lon, precision, encontrado FROM municipios_geo").fetchall()

    def prioridad(m):
        if (m["municipio"], m["provincia"]) in atipicos:
            return 0
        return 1 if m["lat"] is None else 2

    ruta.parent.mkdir(parents=True, exist_ok=True)
    with open(ruta, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["municipio", "provincia", "aviso", "encontrado_como", "coordenadas_actuales",
                    "ver_en_mapa", "buscar_en_mapa", "coordenadas"])
        for m in sorted(filas, key=lambda m: (prioridad(m), m["provincia"] or "", m["municipio"] or "")):
            actual = f"{m['lat']:.6f},{m['lon']:.6f}" if m["lat"] is not None else ""
            aviso = (f"a {atipicos[(m['municipio'], m['provincia'])]} km del resto de la provincia"
                     if (m["municipio"], m["provincia"]) in atipicos else ("sin resultado" if m["lat"] is None else ""))
            w.writerow([m["municipio"], m["provincia"], aviso, m["encontrado"] or "", actual,
                        f"https://www.google.com/maps?q={actual}" if actual else "",
                        "https://www.google.com/maps/search/?api=1&query=" + quote(f"{m['municipio']} {m['provincia']}"),
                        ""])
    return True
