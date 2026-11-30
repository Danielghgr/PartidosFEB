"""
Genera plantillas CSV para revisar coordenadas (solo si los archivos no existen):
  data/lugares_manual.csv      pabellones de Madrid (coordenadas exactas de cada pabellón)
  data/municipios_manual.csv   municipios del resto de España (centro del municipio; primero los dudosos)

Cómo usarlo:
1. Ejecuta actualizar.py al menos una vez y después este archivo.
2. Abre el CSV con Excel o LibreOffice. Para cada fila, abre 'ver_en_mapa' y comprueba si el punto es correcto.
3. Si está mal, abre 'buscar_en_mapa', haz clic derecho sobre el sitio correcto en Google Maps, copia las
   coordenadas y pégalas en la columna 'coordenadas'. Solo hay que rellenar las que estén mal.
4. Guarda como CSV (UTF-8) con el mismo nombre. NO lo guardes como .xlsx.
5. Ejecuta actualizar.py (o sube los CSV al repositorio para que los aplique GitHub Actions).
"""
import config
import db
import lugares

con = db.conectar("completo")
for nombre, creada, ruta in (
        ("pabellones de Madrid", lugares.plantilla_revision(con, config.ARCHIVO_LUGARES_MANUAL), config.ARCHIVO_LUGARES_MANUAL),
        ("municipios", lugares.plantilla_municipios(con, config.ARCHIVO_MUNICIPIOS_MANUAL), config.ARCHIVO_MUNICIPIOS_MANUAL)):
    print(("Creado" if creada else "Ya existe (no se sobrescribe)") + f" [{nombre}]:", ruta)
