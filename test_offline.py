"""
Prueba SIN RED de toda la lógica (navegación ASP.NET, parseo, SQLite, detección de cambios)
contra un sitio FEB simulado. Ejecuta:  python test_offline.py
No valida que el HTML real de la FEB coincida; para eso sirve MODO="prueba" en config.py.
"""
import sqlite3
import tempfile
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup

import json

import actualizar
import config
import db
import exportar
import feb
import lugares

N_G, N_G_NAME, N_J_NAME, N_T_NAME = "g", "_ctl0:Main:gruposDropDownList", "_ctl0:Main:jornadasDropDownList", "_ctl0:Main:temporadasDropDownList"
JORNADAS = [("Jornada 1(14/11/2026)", "1"), ("Jornada 2(21/11/2026)", "2"),
            ("Jornada 3(28/11/2026)", "3"), ("Jornada 4(05/12/2026)", "4")]
FECHAS = {"1": "14/11/2026", "2": "21/11/2026", "3": "28/11/2026", "4": "05/12/2026"}
GRUPOS = [('Liga Regular "A"', "0"), ('Liga Regular "B"', "1")]


class SitioFalso:
    def __init__(self):
        self.hora_cambiada = False
        self.peticiones = 0

    def _partidos(self, g, j):
        base = 1000 * (g + 1) + 10 * int(j)
        t = g * 10
        return [(base + 1, t + 1, t + 2), (base + 2, t + 3, t + 4)]

    def _tabla(self, g, j):
        if j not in FECHAS:
            return ""
        filas = ""
        for pid, a, b in self._partidos(g, j):
            jugado = int(j) <= 2
            res = "80-70" if jugado else "*-*"
            hora = "20:30" if (self.hora_cambiada and pid == 2031) else "19:00"
            filas += (f'<tr><td><a href="/Equipo.aspx?i={a}">Equipo {a}</a> - <a href="/Equipo.aspx?i={b}">Equipo {b}</a></td>'
                      f'<td><a href="/Partido.aspx?p={pid}">{res}</a></td><td>{FECHAS[j]}</td><td>{hora}</td></tr>')
        return ('<table><tr><th>Equipos</th><th>Resultado</th><th>Fecha</th><th>Hora</th></tr>' + filas + '</table>')

    def pagina(self, g, j):
        opts = lambda lst, sel: "".join(f'<option value="{v}"{" selected" if v == sel else ""}>{t}</option>' for t, v in lst)
        clasif = '<table><tr><th>Pos</th><th>Equipo</th><th>PJ</th><th>PG</th><th>PP</th><th>PF</th><th>PC</th></tr>'
        for i, tid in enumerate([g * 10 + n for n in (1, 2, 3, 4)], 1):
            clasif += f'<tr><td>{i}</td><td><a href="/Equipo.aspx?i={tid}">Equipo {tid}</a></td><td>2</td><td>{3 - i}</td><td>{i - 1}</td><td>160</td><td>150</td></tr>'
        clasif += "</table>"
        sig = str(int(j) + 1)
        return BeautifulSoup(
            f'<form method="post" action="/resultados/x/3/2026">'
            f'<input type="hidden" name="__VIEWSTATE" value="vs-{g}-{j}"><input type="hidden" name="__EVENTTARGET" value="">'
            f'<select name="{N_T_NAME}"><option value="2026" selected>2026/2027</option><option value="2025">2025/2026</option></select>'
            f'<select name="{N_G_NAME}">{opts(GRUPOS, str(g))}</select>'
            f'<select name="{N_J_NAME}">{opts(JORNADAS, j)}</select></form>'
            f'{self._tabla(g, j)}{clasif}{self._tabla(g, sig)}', "html.parser")

    def ficha(self, pid):
        return BeautifulSoup(
            f'<div>Fecha 28/11/2026 - 19:00</div><div><span>Árbitros</span><span>GARCIA MARTIN, GUILLERMO</span>'
            f'<span>FRANCO CASILLAS, JUAN</span></div><div><span>Pista</span><span>ALFREDO ESPINIELLA, PABELLON</span>'
            f'<span>{"Rozas de Madrid, Las (Madrid)" if int(pid) % 2 == 0 else "Roda, La (Albacete)"}</span></div>'
            f'<p>Esta información es provisional</p>', "html.parser")

    def peticion(self, url, data=None, intentos=3):
        self.peticiones += 1
        if "/partido/" in url:
            return self.ficha(url.rsplit("/", 1)[1]), url, ""
        if data is None:
            return self.pagina(0, "3"), url, ""
        g, j = int(data[N_G_NAME]), data[N_J_NAME]
        if data["__EVENTTARGET"] == N_G_NAME:
            j = "3"   # al cambiar de grupo, la web vuelve a la jornada actual
        return self.pagina(g, j), url, ""


def contar(con, sql, *args):
    return con.execute(sql, args).fetchone()[0]


def pruebas_unitarias():
    casos = {
        "Rozas de Madrid, Las (Madrid)": ("Las Rozas de Madrid", "Madrid"),
        "Coruña, A (A Coruña)": ("A Coruña", "A Coruña"),
        "Ejido, El (Almería)": ("El Ejido", "Almería"),
        "Alicante/Alacant (Alicante)": ("Alicante", "Alicante"),
        "Elche/Elx (Alicante)": ("Elche", "Alicante"),
        "Madrid (Madrid)": ("Madrid", "Madrid"),
        "Hospitalet de Llobregat, L' (Barcelona)": ("L'Hospitalet de Llobregat", "Barcelona"),
        "Palmas de Gran Canaria, Las (Las Palmas)": ("Las Palmas de Gran Canaria", "Las Palmas"),
    }
    for entrada, esperado in casos.items():
        assert lugares.limpiar_localidad(entrada) == esperado, (entrada, lugares.limpiar_localidad(entrada))
    assert lugares.pista_para_busqueda("ALFREDO ESPINIELLA, PABELLON") == "Pabellón Alfredo Espiniella"
    assert lugares.pista_para_busqueda("MOVISTAR ARENA") == "Movistar Arena"
    assert lugares.clave("POLIDEPORTIVO FERNANDO MARTÍN") == "polideportivo fernando martin"

    # Pista habitual: solo se pide la ficha del equipo sin pista conocida
    config.DIR_DATOS = Path(tempfile.mkdtemp())
    con = db.conectar("completo")
    base = dict(competicion_id=1, temporada="t", grupo='Liga Regular "A"', jornada=9, jornada_texto="J9",
                puntos_local=None, puntos_visitante=None, hora="19:00")
    db.guardar_partido(con, {**base, "id_partido": "1", "id_local": "A", "local": "A", "id_visitante": "B",
                             "visitante": "B", "fecha": "2026-12-20"}, "x")
    db.guardar_partido(con, {**base, "id_partido": "2", "id_local": "B", "local": "B", "id_visitante": "A",
                             "visitante": "A", "fecha": "2027-01-10"}, "x")
    db.guardar_partido(con, {**base, "id_partido": "3", "id_local": "B", "local": "B", "id_visitante": "C",
                             "visitante": "C", "fecha": "2027-01-17"}, "x")
    con.execute("UPDATE partidos SET pista='PISTA B', localidad='Madrid (Madrid)' WHERE id_partido='2'")
    pedidas = []
    feb.peticion = lambda url, data=None, intentos=3: (pedidas.append(url) or SitioFalso().ficha(url.rsplit("/", 1)[1]), url, "")
    stats = {"fichas": 0, "errores": 0}
    actualizar.fichas_sedes_habituales(con, "completo", stats)
    assert [u.rsplit("/", 1)[1] for u in pedidas] == ["1"], pedidas      # A sin pista -> su próximo partido en casa
    print("OK pista habitual")

    db.guardar_partido(con, {**base, "id_partido": "4", "grupo": 'LIGA REGULAR GRUPO "A"', "id_local": "D",
                             "local": "D", "id_visitante": "E", "visitante": "E", "fecha": "2026-12-20"}, "x")
    assert con.execute("SELECT fase FROM partidos WHERE id_partido='4'").fetchone()[0] == "regular"
    db.guardar_partido(con, {**base, "id_partido": "5", "grupo": "Supercopa Final", "id_local": "D",
                             "local": "D", "id_visitante": "E", "visitante": "E", "fecha": "2026-12-20"}, "x")
    assert con.execute("SELECT fase FROM partidos WHERE id_partido='5'").fetchone()[0] == "otra"
    print("OK fase")

    # CSV manual: separador ';' (Excel en español), coordenadas pegadas desde Google Maps, filas en blanco
    config.ARCHIVO_LUGARES_MANUAL = config.DIR_DATOS / "lugares_manual.csv"
    lugares.actualizar_sedes(con, "x")
    assert lugares.plantilla_revision(con, config.ARCHIVO_LUGARES_MANUAL, ["Madrid"]) is True
    assert lugares.plantilla_revision(con, config.ARCHIVO_LUGARES_MANUAL, ["Madrid"]) is False   # no sobrescribe
    plantilla = config.ARCHIVO_LUGARES_MANUAL.read_text(encoding="utf-8-sig")
    assert plantilla.splitlines()[0] == "pista;municipio;precision_actual;coordenadas_actuales;ver_en_mapa;buscar_en_mapa;coordenadas"
    assert "PISTA B;Madrid" in plantilla and "google.com/maps/search" in plantilla
    assert lugares.aplicar_manuales(con) == 0                                       # plantilla sin rellenar: nada que aplicar
    config.ARCHIVO_LUGARES_MANUAL.write_text('pista;municipio;coordenadas\nPISTA B;Madrid;"40,4530, -3,6883"\n'
                                             'OTRA;Madrid;"99, 99"\n', encoding="utf-8-sig")
    assert lugares.aplicar_manuales(con) == 1
    fila = con.execute("SELECT lat, lon, precision FROM sedes WHERE pista='PISTA B'").fetchone()
    assert tuple(fila) == (40.453, -3.6883, "manual"), tuple(fila)
    assert lugares._coordenadas({"coordenadas": "40.4167, -3.7035"}) == (40.4167, -3.7035)
    assert lugares._coordenadas({"lat": "40,5", "lon": "-3,7"}) == (40.5, -3.7)
    assert lugares._coordenadas({"coordenadas": "10, 10"}) is None                  # fuera de España
    print("OK CSV manual y plantilla de revisión")

    # ---- municipios: homónimos, CSV manual y plantilla
    con2 = db.conectar("prueba")
    for i, (mun, lat, lon) in enumerate([("A", 42.0, -8.0), ("B", 42.1, -8.1), ("C", 41.9, -7.9), ("D", 42.2, -8.2),
                                         ("Homonimo", 37.4, -5.98)]):     # Sevilla en lugar de Galicia: ~540 km de la mediana
        con2.execute("INSERT INTO municipios_geo VALUES (?,?,?,?,?,?,?,?)",
                     (f"{mun.lower()}|pontevedra", mun, "Pontevedra", lat, lon, "municipio", f"{mun}, algo", "x"))
        con2.execute("INSERT INTO sedes (sede_id, pista, municipio, provincia) VALUES (?,?,?,?)", (f"s{i}", f"P{i}", mun, "Pontevedra"))
    con2.execute("INSERT INTO sedes (sede_id, pista, municipio, provincia, lat, lon, precision) VALUES ('sm','PM','A','Pontevedra',1,2,'manual')")
    con2.commit()
    at = lugares.detectar_atipicos(con2)
    assert list(at) == [("Homonimo", "Pontevedra")] and at[("Homonimo", "Pontevedra")] > 500, at
    assert lugares.propagar_municipios(con2) == 5                       # la sede 'manual' no se toca
    assert tuple(con2.execute("SELECT lat, lon, precision FROM sedes WHERE sede_id='sm'").fetchone()) == (1, 2, "manual")
    assert tuple(con2.execute("SELECT lat, precision FROM sedes WHERE sede_id='s0'").fetchone()) == (42.0, "municipio")
    config.ARCHIVO_MUNICIPIOS_MANUAL = config.DIR_DATOS / "municipios_manual.csv"
    assert lugares.plantilla_municipios(con2, config.ARCHIVO_MUNICIPIOS_MANUAL) is True
    assert lugares.plantilla_municipios(con2, config.ARCHIVO_MUNICIPIOS_MANUAL) is False
    filas = config.ARCHIVO_MUNICIPIOS_MANUAL.read_text(encoding="utf-8-sig").splitlines()
    assert filas[0].startswith("municipio;provincia;aviso;encontrado_como") and filas[1].startswith("Homonimo;Pontevedra;a "), filas[:2]
    # corrección manual del homónimo (formato Google Maps) -> se aplica y se propaga a la sede
    config.ARCHIVO_MUNICIPIOS_MANUAL.write_text('municipio;provincia;coordenadas\nHomonimo;Pontevedra;"42,0500, -8,0500"\n', encoding="utf-8-sig")
    resultado = lugares.procesar_municipios(con2, "x")
    assert resultado["manuales"] == 1 and not resultado["atipicos"], resultado
    assert tuple(con2.execute("SELECT lat, lon, precision FROM sedes WHERE municipio='Homonimo'").fetchone()) == (42.05, -8.05, "municipio")
    assert con2.execute("SELECT precision FROM municipios_geo WHERE municipio='Homonimo'").fetchone()[0] == "manual"
    print("OK municipios: atípicos, manuales y propagación")

    # Migración de una BD antigua (sin columnas fase/municipio/sede_id)
    ruta = Path(tempfile.mkdtemp()) / "vieja.sqlite"
    vieja = sqlite3.connect(ruta)
    vieja.execute("CREATE TABLE partidos (id_partido TEXT PRIMARY KEY, grupo TEXT)")
    vieja.execute("INSERT INTO partidos VALUES ('1', 'Liga Regular \"A\"'), ('2', 'Supercopa Final')")
    vieja.commit(); vieja.row_factory = sqlite3.Row
    db._migrar(vieja)
    assert [tuple(r) for r in vieja.execute("SELECT id_partido, fase FROM partidos ORDER BY 1")] == [("1", "regular"), ("2", "otra")]
    print("OK migración")


def main():
    sitio = SitioFalso()
    feb.peticion = sitio.peticion
    actualizar.hoy = lambda: date(2026, 11, 27)
    config.DIR_DATOS = Path(tempfile.mkdtemp())
    config.ARCHIVO_LUGARES_MANUAL = config.DIR_DATOS / "lugares_manual.csv"
    config.ARCHIVO_MUNICIPIOS_MANUAL = config.DIR_DATOS / "municipios_manual.csv"
    consultas = []

    def nominatim_falso(q):
        consultas.append(q)
        if q.startswith("Pabellón Alfredo Espiniella"):        # el buscador encuentra el pabellón
            return (40.4967, -3.8776)
        if q == "La Roda, Albacete, España":                    # municipio fuera de Madrid (con nombre encontrado)
            return (39.2087, -2.1585, "La Roda, Albacete, Castilla-La Mancha, España")
        return None
    lugares.consultar_nominatim = nominatim_falso
    config.COMPETICIONES = [{"id": 99, "nombre": "Liga Falsa", "url": "http://falso/resultados", "genero": "M"}]

    # --- 1) completo: todos los grupos y jornadas
    config.MODO = "completo"
    assert actualizar.main() == 0
    con = sqlite3.connect(config.DIR_DATOS / "feb.sqlite")
    n = contar(con, "SELECT COUNT(*) FROM partidos")
    assert n == 16, f"se esperaban 16 partidos y hay {n}"            # 2 grupos x 4 jornadas x 2 partidos
    assert contar(con, "SELECT COUNT(*) FROM partidos WHERE estado='jugado'") == 8
    # La tabla de "próxima jornada" NO debe contaminar la jornada de cada partido
    mal = contar(con, "SELECT COUNT(*) FROM partidos WHERE jornada != CAST(substr(CAST(id_partido AS TEXT),3,1) AS INTEGER)")
    assert mal == 0, "jornada mal asignada por la tabla de próxima jornada"
    assert contar(con, "SELECT COUNT(*) FROM partidos WHERE pista IS NOT NULL") == 8, "fichas: 4 partidos x 2 grupos en ventana"
    fila = con.execute("SELECT arbitros, pista, localidad, provincia FROM partidos WHERE id_partido='1031'").fetchone()
    assert fila[0] == "GARCIA MARTIN, GUILLERMO | FRANCO CASILLAS, JUAN", fila
    assert fila[3] == "Albacete" and "Roda" in fila[2], fila
    fila = con.execute("SELECT provincia, municipio, sede_id FROM partidos WHERE id_partido='1032'").fetchone()
    assert tuple(fila) == ("Madrid", "Las Rozas de Madrid", "alfredo espiniella pabellon|las rozas de madrid|madrid"), tuple(fila)
    assert contar(con, "SELECT COUNT(*) FROM partidos WHERE fase='regular'") == 16
    assert contar(con, "SELECT COUNT(*) FROM clasificacion") == 2 * 4 * 4   # 2 grupos x 4 jornadas x 4 equipos
    assert contar(con, "SELECT COUNT(*) FROM cambios") == 0
    print("OK completo:", n, "partidos")

    # --- 1b) sedes y geolocalización
    sedes = {r[0]: tuple(r[1:]) for r in con.execute("SELECT municipio, provincia, lat, lon, precision FROM sedes")}
    assert len(sedes) == 2, sedes
    assert sedes["Las Rozas de Madrid"] == ("Madrid", 40.4967, -3.8776, "pabellon"), sedes
    assert sedes["La Roda"] == ("Albacete", 39.2087, -2.1585, "municipio"), sedes["La Roda"]   # fuera de Madrid: centro del municipio
    assert sedes["Las Rozas de Madrid"][3] == "pabellon", "en Madrid sigue siendo la coordenada del pabellón"
    assert len(consultas) == 2, consultas       # 1 pabellón de Madrid + 1 municipio
    enc = con.execute("SELECT encontrado, precision FROM municipios_geo WHERE municipio='La Roda'").fetchone()
    assert tuple(enc) == ("La Roda, Albacete, Castilla-La Mancha, España", "municipio"), tuple(enc)
    assert con.execute("SELECT COUNT(*) FROM municipios_geo WHERE provincia='Madrid'").fetchone()[0] == 0, "Madrid no va por municipio"
    print("OK sedes:", sedes)

    # --- 2) segunda pasada con un cambio de hora: debe registrarse
    sitio.hora_cambiada = True
    assert actualizar.main() == 0
    cam = con.execute("SELECT id_partido, campo, anterior, nuevo FROM cambios").fetchall()
    assert [tuple(c) for c in cam] == [("2031", "hora", "19:00", "20:30")], cam
    assert contar(con, "SELECT COUNT(*) FROM partidos") == 16, "no debe duplicar partidos"
    print("OK cambios detectados:", [tuple(c) for c in cam])

    assert len(consultas) == 2, "las sedes y municipios ya geolocalizados no deben volver a consultarse"

    # --- 2b) exportación para la web
    config.DIR_EXPORT = Path(tempfile.mkdtemp())
    con.row_factory = sqlite3.Row                    # como hace db.conectar
    exportar.hoy = lambda: date(2026, 11, 27)
    con.execute("UPDATE partidos SET pista=NULL, localidad=NULL, provincia=NULL, sede_id=NULL, municipio=NULL "
                "WHERE id_partido='1042'")            # sin ficha -> debe usar la sede habitual de su equipo local
    con.commit()
    partidos, meta = exportar.exportar(con)
    assert meta["partidos"] == 8 and len(partidos) == 8, meta
    por_id = {x["id"]: x for x in partidos}
    x = por_id["1031"]
    assert x["competicion"]["nombre"] == "Liga Falsa" and x["fase"] == "regular" and x["fecha"] == "2026-11-28"
    assert x["local"]["pos"] == 1 and x["visitante"]["pos"] == 2 and x["local"]["pj"] == 2, x["local"]
    assert len(x["local"]["ultimos"]) == 2 and x["local"]["ultimos"][0]["gano"] is True, x["local"]["ultimos"]
    assert len(x["enfrentamientos"]) == 2 and x["enfrentamientos"][0]["puntos_local"] == 80
    assert x["arbitros"] == ["GARCIA MARTIN, GUILLERMO", "FRANCO CASILLAS, JUAN"]
    assert x["sede"]["provincia"] == "Albacete" and x["sede"]["lat"] == 39.2087 and x["sede"]["precision"] == "municipio"
    y = por_id["1032"]
    assert y["sede"]["municipio"] == "Las Rozas de Madrid" and y["sede"]["lat"] == 40.4967 and y["sede"]["habitual"] is False
    z = por_id["1042"]                                 # local = equipo 3, que juega en 1032 (Madrid)
    assert z["sede"] and z["sede"]["habitual"] is True and z["sede"]["municipio"] == "Las Rozas de Madrid", z["sede"]
    assert isinstance(x["cambios_recientes"], list)
    assert meta["provincias"] == ["Albacete", "Madrid"] and meta["con_coordenadas"] == 8, meta     # ahora todos tienen coordenadas
    assert json.loads((config.DIR_EXPORT / "partidos.json").read_text(encoding="utf-8"))[0]["id"]
    assert json.loads((config.DIR_EXPORT / "meta.json").read_text(encoding="utf-8"))["partidos"] == 8
    print("OK exportación:", meta["partidos"], "partidos,", meta["con_coordenadas"], "con coordenadas")

    # --- 3) modo rapido: solo jornadas 2, 3 y 4 (14/11 queda fuera de la ventana)
    config.MODO = "rapido"
    sitio.peticiones = 0
    assert actualizar.main() == 0
    print("OK rapido, peticiones:", sitio.peticiones)

    # --- 4) modo prueba usa su propia base de datos
    config.MODO = "prueba"
    assert actualizar.main() == 0
    assert (config.DIR_DATOS / "feb_prueba.sqlite").exists()
    print("OK prueba")

    # --- 5) anomalía: si desaparecen partidos, debe devolver 1
    config.MODO = "completo"
    sitio_pobre = SitioFalso()
    sitio_pobre._partidos = lambda g, j: SitioFalso._partidos(sitio_pobre, g, j)[:1]
    feb.peticion = sitio_pobre.peticion
    assert actualizar.main() == 1, "debería detectar la caída de partidos"
    print("OK anomalía detectada")
    pruebas_unitarias()
    print("\nTODAS LAS PRUEBAS OFFLINE SUPERADAS")


if __name__ == "__main__":
    main()
