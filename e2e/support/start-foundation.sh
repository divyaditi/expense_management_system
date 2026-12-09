#!/usr/bin/env bash
set -euo pipefail

e2e_root=$(cd "$(dirname "$0")/.." && pwd)
frontend="$e2e_root/../frontend"
runtime="$e2e_root/.tmp"
mkdir -p "$runtime"

if [[ ! -x "$frontend/node_modules/.bin/vite" ]] || ! cmp -s "$frontend/package-lock.json" "$runtime/frontend-package-lock.json"; then
  npm --prefix "$frontend" ci --include=dev --no-audit --prefer-offline
  cp "$frontend/package-lock.json" "$runtime/frontend-package-lock.json"
fi

case "$1" in
  api)
    npm --prefix "$frontend" run build -- --outDir "$runtime/api-dist" --emptyOutDir
    if [[ ! -x "$runtime/venv/bin/python" ]]; then
      python -m venv "$runtime/venv"
    fi
    if ! "$runtime/venv/bin/python" -c 'import uvicorn, fastapi, pydantic_settings, sqlalchemy, pymysql' || ! cmp -s requirements.txt "$runtime/backend-requirements.txt"; then
      "$runtime/venv/bin/python" -m pip install -r requirements.txt
      cp requirements.txt "$runtime/backend-requirements.txt"
    fi
    for name in ${!EXPENSE_@}; do unset "$name"; done
    export EXPENSE_ENVIRONMENT=local
    export PYTHONDONTWRITEBYTECODE=1
    exec "$runtime/venv/bin/python" -m uvicorn --app-dir "$e2e_root/support" foundation_api:create_app --factory --host 127.0.0.1 --port "$2"
    ;;
  preview)
    npm run build -- --outDir "$runtime/preview-dist" --emptyOutDir
    npm run build -- "$e2e_root/support/shared-controls" --config "$e2e_root/support/shared-controls/vite.config.mjs" --base /shared-controls/ --outDir "$runtime/preview-dist/shared-controls" --emptyOutDir
    exec npm run preview -- --host 127.0.0.1 --port "$2" --strictPort --outDir "$runtime/preview-dist"
    ;;
  *) exit 2 ;;
esac
