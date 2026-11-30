"""Base de datos SQLite: esquema, guardado con detección de cambios y control de ejecuciones."""
import json
import sqlite3

import config

ESQUEMA = """
CREATE TABLE IF NOT EXISTS competiciones (
    id INTEGER PRIMARY KEY, nombre TEXT, genero TEXT
);
CREATE TABLE IF NOT EXISTS equipos (
    id_equipo TEXT PRIMARY KEY, nombre TEXT, actualizado TEXT
);
CREATE TABLE IF NOT EXISTS partidos (
    id_partido TEXT PRIMARY KEY,
    competicion_id INTEGER, temporada TEXT, grupo TEXT, jornada INTEGER, jornada_texto TEXT,
    id_local TEXT, local TEXT, id_visitante TEXT, visitante TEXT,
    fecha TEXT, hora TEXT,
    puntos_local INTEGER, puntos_visitante INTEGER,
    estado TEXT,                         -- 'programado' | 'jugado'
    fase TEXT,                           -- 'regular' | 'otra' (supercopa, play-off...)
    municipio TEXT, sede_id TEXT,
    pista TEXT, localidad TEXT, provincia TEXT, pista_raw TEXT,
    arbitros TEXT, arbitros_raw TEXT,
    ficha_fecha TEXT, ficha_hora TEXT, ficha_actualizada TEXT,
    visto TEXT
);
CREATE INDEX IF NOT EXISTS idx_partidos_fecha ON partidos(fecha, hora);
CREATE INDEX IF NOT EXISTS idx_partidos_comp ON partidos(competicion_id, temporada, grupo);
CREATE TABLE IF NOT EXISTS sedes (
    sede_id TEXT PRIMARY KEY, pista TEXT, municipio TEXT, provincia TEXT,
    lat REAL, lon REAL,
    precision TEXT,                      -- 'manual' | 'pabellon' | 'municipio' | 'ninguna' | NULL (pendiente)
    actualizado TEXT
);
CREATE TABLE IF NOT EXISTS municipios_geo (
    clave TEXT PRIMARY KEY, municipio TEXT, provincia TEXT, lat REAL, lon REAL,
    precision TEXT,                      -- 'municipio' | 'manual' | 'ninguna'
    encontrado TEXT,                     -- nombre con el que lo encontró el buscador (para revisar homónimos)
    actualizado TEXT
);
CREATE TABLE IF NOT EXISTS clasificacion (
    competicion_id INTEGER, temporada TEXT, grupo TEXT, jornada INTEGER, id_equipo TEXT,
    equipo TEXT, posicion INTEGER, pj INTEGER, pg INTEGER, pp INTEGER, pf INTEGER, pc INTEGER,
    fila_json TEXT,
    PRIMARY KEY (competicion_id, temporada, grupo, jornada, id_equipo)
);
CREATE TABLE IF NOT EXISTS cambios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    id_partido TEXT, campo TEXT, anterior TEXT, nuevo TEXT, detectado TEXT
);
CREATE TABLE IF NOT EXISTS ejecuciones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    inicio TEXT, fin TEXT, modo TEXT, partidos INTEGER, fichas INTEGER, errores INTEGER
);
"""


def conectar(modo):
    config.DIR_DATOS.mkdir(parents=True, exist_ok=True)
    nombre = "feb_prueba.sqlite" if modo == "prueba" else "feb.sqlite"
    con = sqlite3.connect(config.DIR_DATOS / nombre)
    con.row_factory = sqlite3.Row
    con.executescript(ESQUEMA)
    _migrar(con)
    return con


def _migrar(con):
    """Añade columnas nuevas a bases de datos creadas con versiones anteriores."""
    cols = {r["name"] for r in con.execute("PRAGMA table_info(partidos)")}
    for col in ("fase", "municipio", "sede_id"):
        if col not in cols:
            con.execute(f"ALTER TABLE partidos ADD COLUMN {col} TEXT")
    con.execute("UPDATE partidos SET fase = CASE WHEN grupo LIKE 'Liga Regular%' THEN 'regular' ELSE 'otra' END "
                "WHERE fase IS NULL")
    con.execute("UPDATE partidos SET fase='regular' WHERE fase='otra' AND LOWER(grupo) LIKE 'liga regular%'")
    con.commit()


def guardar_competiciones(con, competiciones):
    for c in competiciones:
        con.execute(
            "INSERT INTO competiciones (id, nombre, genero) VALUES (?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET nombre=excluded.nombre, genero=excluded.genero",
            (c["id"], c["nombre"], c.get("genero")))


def guardar_equipo(con, id_equipo, nombre, ahora):
    con.execute(
        "INSERT INTO equipos (id_equipo, nombre, actualizado) VALUES (?, ?, ?) "
        "ON CONFLICT(id_equipo) DO UPDATE SET nombre=excluded.nombre, actualizado=excluded.actualizado",
        (id_equipo, nombre, ahora))


def _registrar_cambio(con, id_partido, campo, anterior, nuevo, ahora):
    con.execute("INSERT INTO cambios (id_partido, campo, anterior, nuevo, detectado) VALUES (?,?,?,?,?)",
                (id_partido, campo, anterior, nuevo, ahora))


def guardar_partido(con, p, ahora):
    """Inserta o actualiza los datos del listado de resultados. Registra cambios de fecha/hora."""
    p = dict(p)
    p["estado"] = ("jugado" if p["puntos_local"] is not None
                   and (p["puntos_local"], p["puntos_visitante"]) != (0, 0) else "programado")
    p["visto"] = ahora
    p["fase"] = "regular" if (p.get("grupo") or "").lower().startswith("liga regular") else "otra"
    previo = con.execute("SELECT fecha, hora FROM partidos WHERE id_partido=?", (p["id_partido"],)).fetchone()
    if previo is None:
        con.execute(
            """INSERT INTO partidos (id_partido, competicion_id, temporada, grupo, jornada, jornada_texto,
                   id_local, local, id_visitante, visitante, fecha, hora,
                   puntos_local, puntos_visitante, estado, fase, visto)
               VALUES (:id_partido, :competicion_id, :temporada, :grupo, :jornada, :jornada_texto,
                   :id_local, :local, :id_visitante, :visitante, :fecha, :hora,
                   :puntos_local, :puntos_visitante, :estado, :fase, :visto)""", p)
        return "nuevo"
    for campo in ("fecha", "hora"):
        if previo[campo] and p[campo] and previo[campo] != p[campo]:
            _registrar_cambio(con, p["id_partido"], campo, previo[campo], p[campo], ahora)
    con.execute(
        """UPDATE partidos SET competicion_id=:competicion_id, temporada=:temporada, grupo=:grupo,
               jornada=:jornada, jornada_texto=:jornada_texto, id_local=:id_local, local=:local,
               id_visitante=:id_visitante, visitante=:visitante,
               fecha=COALESCE(:fecha, fecha), hora=COALESCE(:hora, hora),
               puntos_local=:puntos_local, puntos_visitante=:puntos_visitante,
               estado=:estado, fase=:fase, visto=:visto
           WHERE id_partido=:id_partido""", p)
    return "actualizado"


def guardar_ficha(con, id_partido, f, ahora):
    """Guarda pista y árbitros de la ficha. Registra cambios respecto a lo anterior."""
    previo = con.execute("SELECT pista, arbitros FROM partidos WHERE id_partido=?", (id_partido,)).fetchone()
    if previo is None:
        return
    for campo in ("pista", "arbitros"):
        if previo[campo] and f[campo] and previo[campo] != f[campo]:
            _registrar_cambio(con, id_partido, campo, previo[campo], f[campo], ahora)
    con.execute(
        """UPDATE partidos SET pista=?, localidad=?, provincia=?, pista_raw=?, arbitros=?, arbitros_raw=?,
               ficha_fecha=?, ficha_hora=?, ficha_actualizada=? WHERE id_partido=?""",
        (f["pista"], f["localidad"], f["provincia"], f["pista_raw"], f["arbitros"], f["arbitros_raw"],
         f["fecha_ficha"], f["hora_ficha"], ahora, id_partido))


def guardar_clasificacion(con, ctx, filas):
    for r in filas:
        con.execute(
            """INSERT OR REPLACE INTO clasificacion (competicion_id, temporada, grupo, jornada, id_equipo,
                   equipo, posicion, pj, pg, pp, pf, pc, fila_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (ctx["competicion_id"], ctx["temporada"], ctx["grupo"], ctx["jornada"], r["id_equipo"],
             r["equipo"], r["posicion"], r["pj"], r["pg"], r["pp"], r["pf"], r["pc"],
             json.dumps(r["fila"], ensure_ascii=False)))


def ultima_ejecucion_correcta(con, modo):
    return con.execute(
        "SELECT partidos FROM ejecuciones WHERE modo=? AND errores=0 ORDER BY id DESC LIMIT 1", (modo,)
    ).fetchone()


def registrar_ejecucion(con, inicio, fin, modo, partidos, fichas, errores):
    con.execute("INSERT INTO ejecuciones (inicio, fin, modo, partidos, fichas, errores) VALUES (?,?,?,?,?,?)",
                (inicio, fin, modo, partidos, fichas, errores))
