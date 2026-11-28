"""Consultas de revisión sobre data/feb.sqlite. Ejecuta este archivo y pega la salida si algo no cuadra."""
import sqlite3
from pathlib import Path

con = sqlite3.connect(Path(__file__).parent / "data" / "feb.sqlite")
consultas = {
    "1) Grupos/fases por competición (para distinguir liga regular de otras fases)":
        "SELECT c.nombre, p.grupo, p.fase, COUNT(*) AS partidos FROM partidos p "
        "JOIN competiciones c ON c.id = p.competicion_id GROUP BY c.nombre, p.grupo, p.fase ORDER BY c.nombre, p.grupo",
    "2) Estado de las sedes por provincia":
        "SELECT provincia, COUNT(*) AS sedes, SUM(lat IS NOT NULL) AS con_coordenadas, "
        "SUM(precision='ninguna') AS sin_resultado FROM sedes GROUP BY provincia ORDER BY sedes DESC LIMIT 15",
    "3) Sedes de Madrid con sus coordenadas":
        "SELECT municipio, pista, lat, lon, precision FROM sedes WHERE provincia='Madrid' ORDER BY municipio, pista",
    "4) Equipos locales sin pista conocida":
        "SELECT DISTINCT local FROM partidos WHERE estado='programado' AND (pista IS NULL OR pista='') "
        "AND id_local NOT IN (SELECT id_local FROM partidos WHERE pista != '') LIMIT 20",
    "5) Municipios distintos tras normalizar (muestra)":
        "SELECT municipio, provincia, COUNT(DISTINCT sede_id) AS sedes FROM partidos "
        "WHERE municipio IS NOT NULL GROUP BY municipio, provincia ORDER BY provincia, municipio LIMIT 40",
}
for titulo, sql in consultas.items():
    print(f"\n== {titulo}")
    cur = con.execute(sql)
    print([d[0] for d in cur.description])
    for fila in cur.fetchall():
        print(fila)
