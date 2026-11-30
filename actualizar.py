"""
Actualiza la base de datos SQLite con partidos, clasificaciones y fichas de partido (pista, árbitros).

Uso en PyCharm: edita config.py (MODO) y pulsa Run sobre este archivo.
Uso en consola:  FEB_MODO=completo python actualizar.py
Código de salida: 0 = correcto; 1 = errores o anomalía (para que GitHub Actions no publique datos malos).
"""
import sys
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import config
import db
import feb
import lugares


def ahora():
    return datetime.now(ZoneInfo("Europe/Madrid"))


def hoy():
    return ahora().date()


def jornadas_a_visitar(opciones, modo):
    """En modo rápido/prueba solo las jornadas con fecha cercana a hoy; en completo, todas."""
    if modo == "completo":
        return list(opciones)
    h = hoy()
    seleccion = []
    for texto, valor in opciones:
        _, f = feb.parsear_jornada(texto)
        if f is None:
            seleccion.append((texto, valor))
            continue
        d = date.fromisoformat(f)
        if h - timedelta(days=config.RAPIDO_DIAS_ATRAS) <= d <= h + timedelta(days=config.RAPIDO_DIAS_ADELANTE):
            seleccion.append((texto, valor))
    if modo == "prueba":
        seleccion = seleccion[:config.PRUEBA_JORNADAS]
    return seleccion


def procesar_competicion(con, comp, modo, stats):
    print(f"\n=== {comp['nombre']} ===")
    soup, url, _ = feb.peticion(comp["url"])
    sels = feb.clasificar_selects(soup)
    temporada = feb.texto_seleccionado(sels["temporada"], soup) if sels["temporada"] else ""
    grupos = list(sels["grupo"][1]) if sels["grupo"] else [(None, None)]
    if modo == "prueba":
        grupos = grupos[:config.PRUEBA_GRUPOS]

    for _, gvalor in grupos:
        if gvalor is not None and gvalor != feb.valor_seleccionado(sels["grupo"], soup):
            soup, url = feb.cambiar(soup, url, sels["grupo"][0], gvalor)
            sels = feb.clasificar_selects(soup)
        grupo = feb.texto_seleccionado(sels["grupo"], soup) if sels["grupo"] else ""

        if sels["jornada"]:
            opciones = jornadas_a_visitar(sels["jornada"][1], modo)
        else:
            opciones = [(None, None)]
            stats["avisos"].append(f"{comp['nombre']} / {grupo}: sin desplegable de jornadas; solo se lee la página actual")

        n_grupo = 0
        for _, jvalor in opciones:
            if jvalor is not None and jvalor != feb.valor_seleccionado(sels["jornada"], soup):
                soup, url = feb.cambiar(soup, url, sels["jornada"][0], jvalor)
                sels = feb.clasificar_selects(soup)
            jtexto = feb.texto_seleccionado(sels["jornada"], soup) if sels["jornada"] else ""
            num_j, fecha_j = feb.parsear_jornada(jtexto)

            resultados, clasif = feb.parsear_pagina(soup)
            tabla = resultados[0] if resultados else []
            ctx = {"competicion_id": comp["id"], "temporada": temporada, "grupo": grupo,
                   "jornada": num_j, "jornada_texto": jtexto}

            # Comprobación de coherencia: las fechas de la tabla deben rondar la fecha de la jornada
            if fecha_j and tabla:
                fechas = [date.fromisoformat(m["fecha"]) for m in tabla if m["fecha"]]
                if fechas and all(abs((f - date.fromisoformat(fecha_j)).days) > 10 for f in fechas):
                    stats["avisos"].append(
                        f"{comp['nombre']} / {grupo} / {jtexto}: las fechas de los partidos no encajan con la jornada")

            t = ahora().isoformat(timespec="seconds")
            for m in tabla:
                db.guardar_partido(con, {**m, **ctx}, t)
                db.guardar_equipo(con, m["id_local"], m["local"], t)
                db.guardar_equipo(con, m["id_visitante"], m["visitante"], t)
                stats["ids"].add(m["id_partido"])
                n_grupo += 1
            if clasif:
                db.guardar_clasificacion(con, ctx, clasif[0])
            if not tabla:
                stats["avisos"].append(f"{comp['nombre']} / {grupo} / {jtexto}: sin partidos reconocidos")

        con.commit()
        stats["por_comp"][comp["nombre"]] = stats["por_comp"].get(comp["nombre"], 0) + n_grupo
        print(f"  [{temporada}] {grupo}: {len(opciones)} jornadas, {n_grupo} filas de partido")


def descargar_fichas(con, modo, stats):
    h = hoy()
    fin = h + timedelta(days=config.VENTANA_FICHAS_DIAS)
    ids = [r["id_partido"] for r in con.execute(
        "SELECT id_partido FROM partidos WHERE estado='programado' AND fecha>=? AND fecha<=? "
        "ORDER BY fecha, hora", (h.isoformat(), fin.isoformat()))]
    if modo == "prueba":
        ids = ids[:config.PRUEBA_FICHAS]
    print(f"\n=== Fichas de partido: {len(ids)} (próximos {config.VENTANA_FICHAS_DIAS} días) ===")
    for n, pid in enumerate(ids, 1):
        try:
            soup, _, _ = feb.peticion(config.URL_PARTIDO.format(id=pid))
            db.guardar_ficha(con, pid, feb.parsear_partido(soup, pid), ahora().isoformat(timespec="seconds"))
            stats["fichas"] += 1
        except Exception as e:  # una ficha que falle no detiene el proceso
            stats["errores"] += 1
            print(f"  ficha {pid}: {e}", file=sys.stderr)
        if n % 25 == 0:
            con.commit()
            print(f"  {n}/{len(ids)}")
    con.commit()


def fichas_sedes_habituales(con, modo, stats):
    """Equipos locales sin ninguna pista conocida: se descarga la ficha de su próximo partido en casa,
    para saber dónde juegan aunque su partido caiga fuera de la ventana de fichas."""
    h = hoy().isoformat()
    ids = [r["id_partido"] for r in con.execute(
        """SELECT p.id_partido FROM partidos p
           WHERE p.estado='programado' AND p.fecha >= :h
             AND p.id_local NOT IN (SELECT id_local FROM partidos WHERE pista IS NOT NULL AND pista != '')
             AND p.fecha = (SELECT MIN(q.fecha) FROM partidos q
                            WHERE q.id_local = p.id_local AND q.estado='programado' AND q.fecha >= :h)
           GROUP BY p.id_local ORDER BY p.fecha""", {"h": h})]
    if modo == "prueba":
        ids = ids[:3]
    if not ids:
        return
    print(f"\n=== Fichas para conocer la pista habitual de {len(ids)} equipos ===")
    for pid in ids:
        try:
            soup, _, _ = feb.peticion(config.URL_PARTIDO.format(id=pid))
            db.guardar_ficha(con, pid, feb.parsear_partido(soup, pid), ahora().isoformat(timespec="seconds"))
            stats["fichas"] += 1
        except Exception as e:
            stats["errores"] += 1
            print(f"  ficha {pid}: {e}", file=sys.stderr)
    con.commit()


def procesar_sedes(con, stats):
    t = ahora().isoformat(timespec="seconds")
    stats["sedes"] = lugares.actualizar_sedes(con, t)
    stats["manuales"] = lugares.aplicar_manuales(con)
    pend = con.execute("SELECT COUNT(*) FROM sedes WHERE precision IS NULL AND provincia IN (%s)"
                       % ",".join("?" * len(config.PROVINCIAS_GEOLOCALIZAR)), config.PROVINCIAS_GEOLOCALIZAR).fetchone()[0]
    if pend and config.GEOLOCALIZAR:
        print(f"\n=== Geolocalizando {pend} sedes ({', '.join(config.PROVINCIAS_GEOLOCALIZAR)}) ===")
    stats["geo_ok"], stats["geo_fallo"] = lugares.geolocalizar(con, t)
    stats["municipios"] = lugares.procesar_municipios(con, t)


def main():
    modo = config.MODO
    if modo not in ("prueba", "rapido", "completo"):
        sys.exit('MODO debe ser "prueba", "rapido" o "completo"')
    inicio = ahora().isoformat(timespec="seconds")
    con = db.conectar(modo)
    db.guardar_competiciones(con, config.COMPETICIONES)
    stats = {"ids": set(), "fichas": 0, "errores": 0, "avisos": [], "por_comp": {}}

    comps = config.COMPETICIONES[:config.PRUEBA_COMPETICIONES] if modo == "prueba" else config.COMPETICIONES
    print(f"Modo: {modo} | competiciones: {len(comps)} | hoy: {hoy()}")
    for comp in comps:
        try:
            procesar_competicion(con, comp, modo, stats)
        except Exception as e:  # una competición que falle no detiene las demás
            stats["errores"] += 1
            con.rollback()
            print(f"  ERROR en {comp['nombre']}: {e}", file=sys.stderr)

    descargar_fichas(con, modo, stats)
    fichas_sedes_habituales(con, modo, stats)
    procesar_sedes(con, stats)

    # Control de calidad: ¿cae de golpe el número de partidos?
    previo = db.ultima_ejecucion_correcta(con, modo)
    # En modo completo el nº de partidos es estable: se compara con la última ejecución correcta.
    # En modo rápido/prueba varía con el calendario (p. ej. parón navideño): solo se alerta si no hay ninguno.
    if modo == "completo":
        anomalia = bool(previo and previo["partidos"] and len(stats["ids"]) < config.UMBRAL_ANOMALIA * previo["partidos"])
    else:
        anomalia = len(stats["ids"]) == 0
    db.registrar_ejecucion(con, inicio, ahora().isoformat(timespec="seconds"), modo,
                           len(stats["ids"]), stats["fichas"], stats["errores"] + (1 if anomalia else 0))
    con.commit()

    print("\n--- RESUMEN ---")
    for nombre, n in stats["por_comp"].items():
        print(f"  {nombre}: {n} filas de partido")
    print(f"  Partidos distintos: {len(stats['ids'])} | fichas: {stats['fichas']} | errores: {stats['errores']}")
    print(f"  Sedes: {stats.get('sedes', 0)} | geolocalizadas ahora: {stats.get('geo_ok', 0)} | "
          f"sin resultado: {stats.get('geo_fallo', 0)} | correcciones manuales aplicadas: {stats.get('manuales', 0)}")
    mu = stats.get("municipios")
    if mu:
        print(f"  Municipios fuera de Madrid: {mu['hechos']} nuevos, {mu['fallidos']} sin resultado, "
              f"{mu['manuales']} manuales, {mu['sedes']} sedes actualizadas")
        if mu["atipicos"]:
            print(f"  REVISAR ({len(mu['atipicos'])} municipios lejos del resto de su provincia; ¿homónimo?):")
            for (m, prov), d in sorted(mu["atipicos"].items(), key=lambda kv: -kv[1])[:10]:
                print(f"    - {m} ({prov}): a {d} km")
    if stats["avisos"]:
        print(f"  Avisos ({len(stats['avisos'])}):")
        for a in stats["avisos"][:15]:
            print(f"    - {a}")
    if anomalia:
        print(f"  ANOMALÍA: {len(stats['ids'])} partidos frente a {previo['partidos']} en la última ejecución correcta.")
    con.close()
    return 1 if (stats["errores"] or anomalia) else 0


if __name__ == "__main__":
    sys.exit(main())
