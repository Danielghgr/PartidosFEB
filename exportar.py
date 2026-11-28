"""
Exporta a JSON los partidos próximos con todo su contexto, para que la web los filtre en el navegador.

Genera en export/:
  partidos.json  partidos programados de los próximos EXPORT_DIAS días, cada uno con: competición, equipos
                 (posición y estadísticas de la clasificación, últimos resultados), sede (con coordenadas
                 si las hay), árbitros, enfrentamientos previos y cambios recientes de fecha/hora/pista.
  meta.json      fecha de generación, rango de fechas y listas para los filtros (competiciones, provincias,
                 municipios).

Uso en PyCharm: ejecuta este archivo (usa la BD según MODO de config.py: "prueba" -> feb_prueba.sqlite).
"""
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import config
import db


def ahora():
    return datetime.now(ZoneInfo("Europe/Madrid"))


def hoy():
    return ahora().date()


# ------------------------------------------------------------ carga de datos
def cargar_clasificacion(con):
    """{(competicion, temporada, grupo): {id_equipo: fila}} usando la jornada con más partidos jugados
    (así vale tanto si la tabla de cada página es la actual como si es la de esa jornada)."""
    por_jornada = defaultdict(list)
    for r in con.execute("SELECT * FROM clasificacion"):
        por_jornada[(r["competicion_id"], r["temporada"], r["grupo"], r["jornada"])].append(r)
    mejor = {}
    for (c, t, g, j), filas in por_jornada.items():
        puntuacion = (sum(r["pj"] or 0 for r in filas), j or 0)
        if (c, t, g) not in mejor or puntuacion > mejor[(c, t, g)][0]:
            mejor[(c, t, g)] = (puntuacion, filas)
    return {k: {r["id_equipo"]: r for r in filas} for k, (_, filas) in mejor.items()}


def cargar_historial(con):
    """Partidos jugados: por equipo (para 'últimos resultados') y por pareja (enfrentamientos previos)."""
    por_equipo, por_pareja = defaultdict(list), defaultdict(list)
    for p in con.execute("SELECT * FROM partidos WHERE estado='jugado' ORDER BY fecha, hora, id_partido"):
        for propio, rival, cond, pf, pc in (
                (p["id_local"], p["visitante"], "L", p["puntos_local"], p["puntos_visitante"]),
                (p["id_visitante"], p["local"], "V", p["puntos_visitante"], p["puntos_local"])):
            por_equipo[(p["competicion_id"], propio)].append(
                {"rival": rival, "cond": cond, "pf": pf, "pc": pc, "gano": pf > pc, "fecha": p["fecha"]})
        por_pareja[(p["competicion_id"], frozenset((p["id_local"], p["id_visitante"])))].append(
            {"fecha": p["fecha"], "local": p["local"], "visitante": p["visitante"],
             "puntos_local": p["puntos_local"], "puntos_visitante": p["puntos_visitante"], "grupo": p["grupo"]})
    return por_equipo, por_pareja


def sede_habitual(con):
    """Para cada equipo local, la sede en la que más veces consta que juega (sirve de estimación
    cuando todavía no hay ficha del partido)."""
    cuentas = defaultdict(Counter)
    for r in con.execute("SELECT id_local, sede_id FROM partidos WHERE sede_id IS NOT NULL"):
        cuentas[r["id_local"]][r["sede_id"]] += 1
    return {equipo: c.most_common(1)[0][0] for equipo, c in cuentas.items()}


# ------------------------------------------------------------- construcción
def _equipo(id_equipo, nombre, clasif, historial, comp_id):
    c = clasif.get(id_equipo)
    ultimos = historial.get((comp_id, id_equipo), [])[-config.EXPORT_ULTIMOS:]
    return {
        "id": id_equipo, "nombre": nombre,
        "pos": c["posicion"] if c else None,
        "pj": c["pj"] if c else None, "pg": c["pg"] if c else None, "pp": c["pp"] if c else None,
        "pf": c["pf"] if c else None, "pc": c["pc"] if c else None,
        "ultimos": ultimos,
    }


def _sede(sede_id, sedes, habitual):
    s = sedes.get(sede_id)
    if not s:
        return None
    return {"pista": s["pista"], "municipio": s["municipio"], "provincia": s["provincia"],
            "lat": s["lat"], "lon": s["lon"], "precision": s["precision"], "habitual": habitual}


def exportar(con):
    h = hoy()
    fin = h + timedelta(days=config.EXPORT_DIAS)
    hace_una_semana = (ahora() - timedelta(days=7)).isoformat(timespec="seconds")

    clasif = cargar_clasificacion(con)
    por_equipo, por_pareja = cargar_historial(con)
    habitual = sede_habitual(con)
    sedes = {r["sede_id"]: r for r in con.execute("SELECT * FROM sedes")}
    comps = {r["id"]: r for r in con.execute("SELECT * FROM competiciones")}
    cambios = defaultdict(list)
    for r in con.execute("SELECT * FROM cambios WHERE detectado >= ? ORDER BY detectado", (hace_una_semana,)):
        cambios[r["id_partido"]].append({"campo": r["campo"], "anterior": r["anterior"],
                                         "nuevo": r["nuevo"], "detectado": r["detectado"]})

    partidos = []
    filas = con.execute(
        "SELECT * FROM partidos WHERE estado='programado' AND fecha >= ? AND fecha <= ? ORDER BY fecha, hora, id_partido",
        (h.isoformat(), fin.isoformat())).fetchall()
    for p in filas:
        comp = comps.get(p["competicion_id"])
        clave_grupo = (p["competicion_id"], p["temporada"], p["grupo"])
        tabla = clasif.get(clave_grupo, {})
        sede_id, es_habitual = p["sede_id"], False
        if not sede_id and habitual.get(p["id_local"]):
            sede_id, es_habitual = habitual[p["id_local"]], True
        partidos.append({
            "id": p["id_partido"],
            "competicion": {"id": p["competicion_id"], "nombre": comp["nombre"] if comp else "",
                            "genero": comp["genero"] if comp else None},
            "grupo": p["grupo"], "fase": p["fase"], "jornada": p["jornada"],
            "fecha": p["fecha"], "hora": p["hora"],
            "local": _equipo(p["id_local"], p["local"], tabla, por_equipo, p["competicion_id"]),
            "visitante": _equipo(p["id_visitante"], p["visitante"], tabla, por_equipo, p["competicion_id"]),
            "equipos_en_grupo": len(tabla) or None,
            "sede": _sede(sede_id, sedes, es_habitual),
            "arbitros": [a.strip() for a in (p["arbitros"] or "").split("|") if a.strip()],
            "enfrentamientos": por_pareja.get((p["competicion_id"], frozenset((p["id_local"], p["id_visitante"]))), []),
            "cambios_recientes": cambios.get(p["id_partido"], []),
            "url": f"https://baloncestoenvivo.feb.es/partido/{p['id_partido']}",
        })

    # Listas para los filtros de la web
    municipios = Counter()
    for x in partidos:
        if x["sede"]:
            municipios[(x["sede"]["municipio"], x["sede"]["provincia"])] += 1
    meta = {
        "generado": ahora().isoformat(timespec="seconds"),
        "desde": h.isoformat(), "hasta": fin.isoformat(),
        "partidos": len(partidos),
        "sin_sede": sum(1 for x in partidos if not x["sede"]),
        "con_coordenadas": sum(1 for x in partidos if x["sede"] and x["sede"]["lat"] is not None),
        "datos_actualizados": con.execute("SELECT MAX(visto) FROM partidos").fetchone()[0],
        "fuente": "Federación Española de Baloncesto (baloncestoenvivo.feb.es)",
        "competiciones": [{"id": c["id"], "nombre": c["nombre"], "genero": c["genero"]} for c in comps.values()],
        "provincias": sorted({p for (_, p) in municipios if p}),
        "municipios": [{"nombre": m, "provincia": p, "partidos": n}
                       for (m, p), n in sorted(municipios.items(), key=lambda kv: (kv[0][1] or "", kv[0][0]))],
    }

    config.DIR_EXPORT.mkdir(parents=True, exist_ok=True)
    for nombre, datos in (("partidos.json", partidos), ("meta.json", meta)):
        (config.DIR_EXPORT / nombre).write_text(
            json.dumps(datos, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return partidos, meta


def main():
    con = db.conectar(config.MODO)
    partidos, meta = exportar(con)
    con.close()
    tam = (config.DIR_EXPORT / "partidos.json").stat().st_size / 1024
    print(f"Exportados {meta['partidos']} partidos ({meta['desde']} a {meta['hasta']}) -> {config.DIR_EXPORT} ({tam:.0f} KB)")
    print(f"  Con sede: {meta['partidos'] - meta['sin_sede']} | con coordenadas: {meta['con_coordenadas']} | "
          f"sin sede: {meta['sin_sede']}")
    por_comp = Counter(p["competicion"]["nombre"] for p in partidos)
    for nombre, n in por_comp.most_common():
        print(f"  {nombre}: {n}")
    sin_clasif = sum(1 for p in partidos if p["local"]["pos"] is None)
    if sin_clasif:
        print(f"  AVISO: {sin_clasif} partidos sin posición en la clasificación")
    return 0


if __name__ == "__main__":
    sys.exit(main())
