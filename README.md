# feb-partidos

Scraper de baloncestoenvivo.feb.es -> base de datos SQLite (`data/feb.sqlite`).
Competiciones: Tercera FEB, Primera FEB, Segunda FEB, LF Endesa, L.F.-2, LF Challenge, Liga U.

## Puesta en marcha (PyCharm)
1. Abre esta carpeta como proyecto y crea un intérprete (venv).
2. `pip install -r requirements.txt`
3. En `config.py` pon tu correo en `USER_AGENT`.
4. Ejecuta `test_offline.py` (sin red). Debe acabar con "TODAS LAS PRUEBAS OFFLINE SUPERADAS".
5. Ejecuta `actualizar.py` con `MODO = "prueba"` (por defecto). Usa `data/feb_prueba.sqlite`.
6. Si la prueba va bien, cambia a `MODO = "completo"` y vuelve a ejecutar (~10-15 min).

## Archivos
- `config.py`      competiciones, modos y ventanas de tiempo (lo único que se edita)
- `feb.py`         peticiones HTTP y parseo del HTML de la FEB
- `db.py`          esquema SQLite, guardado y registro de cambios
- `lugares.py`     normalización de municipios y geolocalización de pabellones (Madrid)
- `consultas.py`   consultas de revisión sobre la base de datos
- `revisar_sedes.py` crea data/lugares_manual.csv para corregir coordenadas de pabellones
- `exportar.py`    genera export/partidos.json y export/meta.json para la web
- `actualizar.py`  programa principal
- `test_offline.py` pruebas con un sitio simulado

## Tablas
partidos, clasificacion, equipos, competiciones, cambios (cambios de fecha/hora/pista/árbitros), ejecuciones.

## Ver los datos
Abre `data/feb.sqlite` con PyCharm (pestaña Database) o con DB Browser for SQLite.
Ejemplo:  SELECT fecha, hora, local, visitante, pista, arbitros FROM partidos
          WHERE estado='programado' ORDER BY fecha, hora LIMIT 20;

## Sedes y geolocalización
- Los pabellones se guardan en la tabla `sedes`. Solo se geolocalizan las de `PROVINCIAS_GEOLOCALIZAR` (Madrid).
- Se usa Nominatim (OpenStreetMap), 1 petición cada ~1,2 s, y el resultado queda en caché en la BD.
- Para corregir una sede: crea `data/lugares_manual.csv` con columnas `pista,municipio,lat,lon`
  (las coordenadas se sacan con clic derecho en Google Maps). Tiene prioridad sobre Nominatim.

## Flujo habitual
1. `actualizar.py`   (MODO "completo" una vez al día; "rapido" varias veces al día)
2. `exportar.py`     genera los JSON de los próximos EXPORT_DIAS días en web/data/

## Revisar coordenadas de las sedes de Madrid
1. Ejecuta `revisar_sedes.py` -> crea `data/lugares_manual.csv` (solo si no existe).
2. Ábrelo con Excel/LibreOffice. Para cada sede abre `ver_en_mapa`; si el punto no es el pabellón,
   abre `buscar_en_mapa`, clic derecho sobre el pabellón en Google Maps, copia las coordenadas y pégalas
   en la columna `coordenadas`. Solo las que estén mal.
3. Guarda como CSV (UTF-8), no como .xlsx. Ejecuta `actualizar.py` para aplicarlas.

## La web (carpeta web/)
Web estática (HTML + CSS + JS, sin dependencias ni compilación) que lee web/data/partidos.json y meta.json.
Filtros: día, franja horaria, provincia, municipio, competición, género, texto libre y "cerca de mí"
(solo sedes con coordenadas, de momento la Comunidad de Madrid). Se puede instalar en el móvil como app (PWA).

Forma más fácil: ejecuta `actualizar.py`, luego `exportar.py` y por último `servir_web.py` (abre el navegador solo).
Si la web dice "No se han podido cargar los datos (data/partidos.json: HTTP 404)", falta ejecutar `exportar.py`.

Probarla en local a mano (NO sirve abrir index.html con doble clic: el navegador bloquea la carga de los JSON):
    1. python actualizar.py     (MODO "rapido" o "completo")
    2. python exportar.py       (crea web/data/*.json)
    3. En la terminal de PyCharm:  python -m http.server 8000 --directory web
    4. Abre http://localhost:8000 en el navegador (para probarla en el móvil: http://IP_DEL_PC:8000 en la misma wifi;
       "cerca de mí" solo funciona en https o localhost).

## Publicación automática (GitHub Actions + GitHub Pages)
Workflows en `.github/workflows/`:
- `actualizar.yml`: 1 ejecución COMPLETA al día (04:30 UTC) y 2 RÁPIDAS (10:00 y 15:00 UTC). También se puede lanzar
  a mano desde la pestaña Actions. Pasos: restaurar la BD -> actualizar.py -> exportar.py -> guardar la BD -> publicar la web.
  Si actualizar.py falla o detecta una anomalía, NO se guarda ni se publica nada (la web sigue con los últimos datos buenos).
- `pruebas.yml`: ejecuta test_offline.py en cada push.

La base de datos no va en la rama principal: se guarda en la rama `datos` con un único commit que se reescribe
en cada ejecución (el repositorio no crece). `data/lugares_manual.csv` SÍ debe estar en la rama principal.

### Puesta en marcha (una sola vez)
1. Crea un repositorio PÚBLICO en GitHub y sube el proyecto (rama `main`). Comprueba con `git status` que
   `data/lugares_manual.csv` está incluido y que no hay ningún .sqlite.
2. Settings > Pages > Build and deployment > Source: **GitHub Actions**.
3. Settings > Actions > General > Workflow permissions: **Read and write permissions**.
4. (Recomendado) Settings > Secrets and variables > Actions > Variables > New repository variable:
   `FEB_USER_AGENT` = `feb-partidos/0.1 (proyecto personal; contacto: tu_correo@ejemplo.com)`.
   Así tu correo no queda publicado en el código.
5. Pestaña Actions > "Actualizar datos y publicar web" > Run workflow > modo **completo** (la primera vez, ~20-30 min).
6. Cuando termine en verde, la web estará en https://TU_USUARIO.github.io/NOMBRE_DEL_REPOSITORIO/

## Geolocalización: dos niveles de precisión
- **Comunidad de Madrid**: coordenadas de cada pabellón (`precision` = `manual` o `pabellon`). Se corrigen en `data/lugares_manual.csv`.
- **Resto de España**: coordenadas del centro del municipio (`precision` = `municipio`), buscadas una sola vez por municipio
  y guardadas en la tabla `municipios_geo`. Se corrigen en `data/municipios_manual.csv` (columnas `municipio;provincia;coordenadas`).
- Al final de `actualizar.py` se listan los municipios que quedan muy lejos del resto de su provincia (posibles homónimos mal
  resueltos). `revisar_sedes.py` genera las dos plantillas de revisión, con esos casos dudosos primero.
- Si los CSV se usan en GitHub Actions, hay que subirlos a la rama principal (`data/`), igual que `lugares_manual.csv`.
- En la web, "Cerca de mí" funciona en toda España: en Madrid la distancia es al pabellón y fuera de Madrid es
  aproximada (se muestra con "~").

## Vista de mapa
- Selector Lista | Mapa. El mapa usa los MISMOS filtros que la lista (día, hora, provincia, municipio, competición, árbitro…).
- Un marcador por ubicación con el número de partidos; al pulsarlo se listan los partidos (día, hora, equipos, competición)
  con enlace a la ficha de la FEB. Marcador sólido = pabellón exacto; borde discontinuo = centro del municipio (aproximado).
- Con "Cerca de mí" se dibuja tu posición y el círculo del radio elegido.
- Los partidos sin coordenadas no aparecen en el mapa; se indica cuántos son.
- Leaflet 1.9.4 y leaflet.markercluster 1.5.3 van incluidos en web/vendor/leaflet (sin CDN) y solo se cargan al abrir el mapa.
- Teselas: OpenStreetMap (https://tile.openstreetmap.org). Su servidor público es gratuito pero pensado para uso moderado;
  si la web tuviera mucho tráfico habría que pasar a un proveedor con plan gratuito (MapTiler, Stadia, Carto...).
