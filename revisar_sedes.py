"""
Genera data/lugares_manual.csv con las sedes de Madrid para revisarlas (solo si el archivo no existe).

Cómo usarlo:
1. Ejecuta este archivo. Crea data/lugares_manual.csv.
2. Ábrelo con Excel o LibreOffice. Para cada sede, abre 'ver_en_mapa' y comprueba si el punto es el pabellón.
3. Si está mal (o es el centro de la ciudad), abre 'buscar_en_mapa', haz clic derecho sobre el pabellón en
   Google Maps, pulsa en las coordenadas para copiarlas y pégalas en la columna 'coordenadas'.
   Solo hay que rellenar las que estén mal; las demás se dejan en blanco.
4. Guarda como CSV (UTF-8) con el mismo nombre. NO lo guardes como .xlsx.
5. Ejecuta actualizar.py: aplica las correcciones y las marca como precisión 'manual'.
"""
import db
import config
import lugares

con = db.conectar("completo")
if lugares.plantilla_revision(con, config.ARCHIVO_LUGARES_MANUAL):
    print("Creado:", config.ARCHIVO_LUGARES_MANUAL)
else:
    print("Ya existe", config.ARCHIVO_LUGARES_MANUAL, "- no se sobrescribe. Bórralo si quieres regenerarlo.")
