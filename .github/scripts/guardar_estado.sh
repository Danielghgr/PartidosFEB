#!/usr/bin/env bash
# Guarda data/feb.sqlite en la rama "datos" con UN SOLO commit que se reescribe en cada ejecución
# (así el repositorio no crece con cada actualización). El historial de cambios vive dentro de la propia BD.
# Requiere la variable ESTADO_REMOTO (URL del repositorio, con credenciales en GitHub Actions).
set -euo pipefail
: "${ESTADO_REMOTO:?Falta ESTADO_REMOTO}"
origen="$(pwd)/data/feb.sqlite"
[ -f "$origen" ] || { echo "No existe $origen"; exit 1; }
tmp="$(mktemp -d)"
cp "$origen" "$tmp/feb.sqlite"
cd "$tmp"
git init --quiet --initial-branch=datos
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add feb.sqlite
git commit --quiet -m "Estado de la base de datos $(date -u +%Y-%m-%dT%H:%MZ)"
git remote add origin "$ESTADO_REMOTO"
git push --quiet --force origin datos
echo "Estado guardado en la rama 'datos' ($(du -h feb.sqlite | cut -f1))"
