#!/usr/bin/env bash
# Recupera data/feb.sqlite de la rama "datos" (si existe) para continuar donde se quedó la última ejecución.
set -euo pipefail
mkdir -p data
if git ls-remote --exit-code --heads origin datos >/dev/null 2>&1; then
  git fetch --quiet --depth=1 origin datos
  git show FETCH_HEAD:feb.sqlite > data/feb.sqlite
  echo "Estado restaurado desde la rama 'datos' ($(du -h data/feb.sqlite | cut -f1))"
else
  echo "No existe la rama 'datos': se empieza desde cero. Usa el modo 'completo' en esta primera ejecución."
fi
