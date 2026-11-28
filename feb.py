"""Acceso HTTP y parseo de baloncestoenvivo.feb.es (resultados, clasificación y ficha de partido)."""
import re
import sys
import time

import requests
from bs4 import BeautifulSoup

import config

sesion = requests.Session()
sesion.headers.update({"User-Agent": config.USER_AGENT})

RE_ID_PARTIDO = re.compile(r"(?:/partido/|[?&]p=)(\d+)", re.I)
RE_ID_EQUIPO = re.compile(r"[?&]i=(\d+)")
RE_FECHA = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})")
RE_HORA = re.compile(r"(\d{1,2}):(\d{2})")


# ---------------------------------------------------------------- red
def peticion(url, data=None, intentos=3):
    """GET (o POST si hay `data`). Devuelve (soup, url_final, html)."""
    for i in range(intentos):
        try:
            r = sesion.post(url, data=data, timeout=30) if data is not None else sesion.get(url, timeout=30)
            r.raise_for_status()
            time.sleep(config.PAUSA)
            return BeautifulSoup(r.text, "html.parser"), r.url, r.text
        except requests.RequestException as e:
            print(f"  aviso: {e} (intento {i + 1}/{intentos})", file=sys.stderr)
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"No se pudo obtener {url}")


# ------------------------------------------------------- utilidades
def fecha_iso(txt):
    m = RE_FECHA.search(txt or "")
    return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}" if m else None


def hora_norm(txt):
    m = RE_HORA.search(txt or "")
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else None


def parsear_jornada(etiqueta):
    """'Jornada 3(18/10/2026)' -> (3, '2026-10-18'). Cualquiera de los dos puede ser None."""
    m = re.match(r"\s*Jornada\s+(\d+)", etiqueta or "", re.I)
    return (int(m.group(1)) if m else None), fecha_iso(etiqueta)


def _num(x):
    try:
        return int(str(x).strip())
    except (TypeError, ValueError):
        return None


# ------------------------------------------------- formulario ASP.NET
def estado_formulario(soup):
    """Campos ocultos (__VIEWSTATE...) + valor seleccionado de cada <select>."""
    data = {}
    for i in soup.select("input[type=hidden]"):
        if i.get("name"):
            data[i["name"]] = i.get("value", "")
    for sel in soup.find_all("select"):
        if not sel.get("name"):
            continue
        op = sel.find("option", selected=True) or sel.find("option")
        if op is not None:
            data[sel["name"]] = op.get("value", op.text.strip())
    return data


def cambiar(soup, url, nombre_select, valor):
    """Simula elegir `valor` en el <select> `nombre_select` (autopostback). Devuelve (soup, url)."""
    data = estado_formulario(soup)
    data[nombre_select] = valor
    data["__EVENTTARGET"] = nombre_select
    data["__EVENTARGUMENT"] = ""
    soup, url, _ = peticion(url, data=data)
    return soup, url


def clasificar_selects(soup):
    """Devuelve {'temporada'|'grupo'|'jornada': (name, [(texto, valor), ...])} (None si falta)."""
    res = {"temporada": None, "grupo": None, "jornada": None}
    for sel in soup.find_all("select"):
        nombre = sel.get("name")
        ops = [(o.text.strip(), o.get("value", o.text.strip())) for o in sel.find_all("option")]
        if not nombre or not ops:
            continue
        n = nombre.lower()
        textos = [t for t, _ in ops]
        if "temporada" in n:
            clave = "temporada"
        elif "jornada" in n:
            clave = "jornada"
        elif "grupo" in n:
            clave = "grupo"
        elif all(re.fullmatch(r"\d{4}/\d{4}", t) for t in textos):
            clave = "temporada"
        elif all(t.lower().startswith("jornada") for t in textos):
            clave = "jornada"
        else:
            clave = "grupo"
        if res[clave] is None:
            res[clave] = (nombre, ops)
    return res


def _opcion_seleccionada(sel_info, soup):
    sel = soup.find("select", attrs={"name": sel_info[0]})
    return sel.find("option", selected=True) or sel.find("option")


def texto_seleccionado(sel_info, soup):
    return _opcion_seleccionada(sel_info, soup).text.strip()


def valor_seleccionado(sel_info, soup):
    op = _opcion_seleccionada(sel_info, soup)
    return op.get("value", op.text.strip())


# ------------------------------------- parseo: resultados/clasificación
def _cabecera(t):
    cab = [c.get_text(strip=True) for c in t.find_all("th")]
    if not cab:
        primera = t.find("tr")
        cab = [c.get_text(strip=True) for c in primera.find_all(["td", "th"])] if primera else []
    return cab


def _tabla_resultados(t):
    partidos = []
    for tr in t.find_all("tr")[1:]:
        tds = tr.find_all("td")
        if len(tds) < 4:
            continue
        eq = [a for a in tds[0].find_all("a") if RE_ID_EQUIPO.search(a.get("href", ""))]
        if len(eq) != 2:
            continue
        id_partido = None
        for a in tr.find_all("a", href=True):
            m = RE_ID_PARTIDO.search(a["href"])
            if m:
                id_partido = m.group(1)
                break
        if not id_partido:
            continue
        pl = pv = None
        mm = re.fullmatch(r"(\d+)-(\d+)", tds[1].get_text(strip=True))
        if mm:
            pl, pv = int(mm.group(1)), int(mm.group(2))
        partidos.append({
            "id_partido": id_partido,
            "local": eq[0].get_text(strip=True),
            "id_local": RE_ID_EQUIPO.search(eq[0]["href"]).group(1),
            "visitante": eq[1].get_text(strip=True),
            "id_visitante": RE_ID_EQUIPO.search(eq[1]["href"]).group(1),
            "puntos_local": pl,
            "puntos_visitante": pv,
            "fecha": fecha_iso(tds[2].get_text(strip=True)),
            "hora": hora_norm(tds[3].get_text(strip=True)),
        })
    return partidos


def _tabla_clasificacion(t, cab):
    filas = []
    for i, tr in enumerate(t.find_all("tr")[1:], 1):
        tds = [td.get_text(strip=True) for td in tr.find_all("td")]
        if len(tds) != len(cab):
            continue
        fila = dict(zip(cab, tds))
        a = tr.find("a", href=RE_ID_EQUIPO)
        id_equipo = RE_ID_EQUIPO.search(a["href"]).group(1) if a else None
        if not id_equipo:
            continue
        pos = None
        for k, v in fila.items():
            if k.lower().strip(". ") in ("pos", "#", "puesto", "posición", "posicion") and v.isdigit():
                pos = int(v)
        if pos is None:
            pos = int(tds[0]) if tds[0].isdigit() else i
        filas.append({
            "id_equipo": id_equipo,
            "equipo": fila.get("Equipo") or a.get_text(strip=True),
            "posicion": pos,
            "pj": _num(fila.get("PJ")), "pg": _num(fila.get("PG")), "pp": _num(fila.get("PP")),
            "pf": _num(fila.get("PF")), "pc": _num(fila.get("PC")),
            "fila": fila,
        })
    return filas


def parsear_pagina(soup):
    """Devuelve (lista_de_tablas_de_resultados, lista_de_tablas_de_clasificación).
    La primera tabla de resultados es la de la jornada seleccionada; las siguientes
    (p. ej. "próxima jornada") se ignoran porque cada jornada se visita por separado."""
    resultados, clasif = [], []
    for t in soup.find_all("table"):
        cab = _cabecera(t)
        if "Resultado" in cab and "Equipos" in cab:
            resultados.append(_tabla_resultados(t))
        elif "PJ" in cab and "Equipo" in cab:
            clasif.append(_tabla_clasificacion(t, cab))
    return resultados, clasif


# --------------------------------------------- parseo: ficha de partido
def campo(soup, etiqueta, siguientes, maximo=12):
    """
    Textos que hay tras la etiqueta (p. ej. 'Árbitros') y antes de la siguiente (p. ej. 'Pista').
    Funciona tanto si etiqueta y valor están en el mismo elemento como en elementos distintos.
    """
    ini = re.compile(rf"^\s*{etiqueta}\b", re.I)
    fin = re.compile(rf"^\s*(?:{siguientes})", re.I)
    for nodo in soup.find_all(string=ini):
        if nodo.parent and nodo.parent.name in ("script", "style"):
            continue
        partes = [ini.sub("", str(nodo), count=1).strip(" :\n\t")]
        n = 0
        for s in nodo.find_all_next(string=True):
            if s is nodo or (s.parent and s.parent.name in ("script", "style")):
                continue
            t = " ".join(str(s).split())
            if not t:
                continue
            if fin.match(t) or n >= maximo:
                break
            partes.append(t)
            n += 1
        partes = [p for p in partes if p]
        if partes:
            return partes
    return []


def separar_arbitros(partes):
    """'APELLIDOS, NOMBRE' por árbitro. Si vienen concatenados en un solo texto se separan con una
    heurística (2 apellidos por árbitro); por eso se conserva también el texto original."""
    if len(partes) >= 2:
        return [p.strip(" ,") for p in partes]
    raw = partes[0] if partes else ""
    trozos = [t.strip() for t in raw.split(",")]
    if len(trozos) < 2:
        return [raw] if raw else []
    arbitros, apellidos = [], trozos[0]
    for i in range(1, len(trozos)):
        tokens = trozos[i].split()
        if i < len(trozos) - 1 and len(tokens) > 2:
            nombre, sig = " ".join(tokens[:-2]), " ".join(tokens[-2:])
        else:
            nombre, sig = " ".join(tokens), ""
        arbitros.append(f"{apellidos}, {nombre}")
        apellidos = sig
    return arbitros


def parsear_partido(soup, id_partido):
    d = {"id_partido": id_partido}

    f = " ".join(campo(soup, "Fecha", r"[ÁA]rbitros?|Pista"))
    d["fecha_ficha"] = fecha_iso(f)
    d["hora_ficha"] = hora_norm(f)

    parts_arb = campo(soup, r"[ÁA]rbitros?", r"Pista")
    d["arbitros_raw"] = " | ".join(parts_arb)
    d["arbitros"] = " | ".join(separar_arbitros(parts_arb))

    parts_pista = campo(soup, "Pista", r"Esta informaci|©")
    d["pista_raw"] = " | ".join(parts_pista)
    if len(parts_pista) >= 2:
        d["pista"], d["localidad"] = parts_pista[0], " ".join(parts_pista[1:])
    else:
        d["pista"], d["localidad"] = (parts_pista[0] if parts_pista else ""), ""
    mp = re.search(r"\(([^)]+)\)\s*$", d["pista_raw"])
    d["provincia"] = mp.group(1) if mp else ""
    return d
