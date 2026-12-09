#!/usr/bin/env bash
set -euo pipefail

e2e_root=$(cd "$(dirname "$0")/.." && pwd)
frontend_source="$e2e_root/../frontend"
runtime="$e2e_root/.tmp"
frontend="$runtime/frontend"
mkdir -p "$frontend"

prepare_frontend() (
  flock 9
  if [[ ! -x "$frontend/node_modules/.bin/vite" ]] || ! cmp -s "$frontend_source/package-lock.json" "$runtime/frontend-build-lock.json"; then
    node "$e2e_root/support/frontend-build-manifest.cjs" "$frontend_source" "$frontend"
    npm --prefix "$frontend" install --package-lock-only --offline --ignore-scripts --include=dev --no-audit --no-fund
    npm --prefix "$frontend" ci --include=dev --no-audit --no-fund --prefer-offline
    cp "$frontend_source/package-lock.json" "$runtime/frontend-build-lock.json"
  fi
  if ! diff -qr "$frontend_source/src" "$frontend/src" >/dev/null 2>&1; then
    rm -rf "$frontend/src"
    cp -R "$frontend_source/src" "$frontend/src"
  fi
  for file in index.html vite.config.js; do
    cmp -s "$frontend_source/$file" "$frontend/$file" || cp "$frontend_source/$file" "$frontend/$file"
  done
) 9>"$runtime/frontend-install.lock"

prepare_backend() (
  flock 9
  backend_python="$runtime/venv/bin/python"
  if [[ ! -x "$backend_python" ]]; then
    python -m venv --without-pip "$runtime/venv"
  fi
  if ! cmp -s requirements.txt "$runtime/backend-requirements.txt" ||
    ! "$backend_python" -c 'import uvicorn, fastapi, pydantic_settings, sqlalchemy, pymysql, pytest_asyncio, argon2, jwt, httpx' 2>/dev/null; then
    installer=(python -m pip --python "$backend_python")
    if ! "${installer[@]}" --version >/dev/null 2>&1; then
      "$backend_python" -m ensurepip
      installer=("$backend_python" -m pip)
    fi
    "${installer[@]}" install --no-compile -r requirements.txt
    cp requirements.txt "$runtime/backend-requirements.txt"
  fi
) 9>"$runtime/backend-install.lock"

case "$1" in
  api|identity|records|budgets)
    export PYTHONDONTWRITEBYTECODE=1
    prepare_backend &
    backend_setup=$!
    trap 'kill "$backend_setup" 2>/dev/null || true' EXIT
    prepare_frontend
    npm --prefix "$frontend" run build -- --outDir "$runtime/$1-dist" --emptyOutDir
    wait "$backend_setup"
    trap - EXIT
    for name in ${!EXPENSE_@}; do unset "$name"; done
    export EXPENSE_ENVIRONMENT=local
    if [[ "$1" == budgets ]]; then
      export E2E_BUDGETS_ORIGIN="https://127.0.0.1:$2"
      openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 2 -subj '/CN=127.0.0.1' \
        -addext 'subjectAltName=IP:127.0.0.1' -keyout "$runtime/budgets.key" \
        -out "$runtime/budgets.crt" 2>"$runtime/budgets-cert.log"
      exec "$runtime/venv/bin/python" -m uvicorn --app-dir "$e2e_root/support" budgets_api:create_app --factory \
        --host 127.0.0.1 --port "$2" --ssl-keyfile "$runtime/budgets.key" --ssl-certfile "$runtime/budgets.crt"
    fi
    if [[ "$1" == records ]]; then
      export E2E_RECORDS_ORIGIN="https://127.0.0.1:$2"
      openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 2 -subj '/CN=127.0.0.1' \
        -addext 'subjectAltName=IP:127.0.0.1' -keyout "$runtime/records.key" \
        -out "$runtime/records.crt" 2>"$runtime/records-cert.log"
      exec "$runtime/venv/bin/python" -m uvicorn --app-dir "$e2e_root/support" records_api:create_app --factory \
        --host 127.0.0.1 --port "$2" --ssl-keyfile "$runtime/records.key" --ssl-certfile "$runtime/records.crt"
    fi
    if [[ "$1" == identity ]]; then
      export E2E_IDENTITY_ORIGIN="https://127.0.0.1:$2"
      openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 2 -subj '/CN=127.0.0.1' \
        -addext 'subjectAltName=IP:127.0.0.1' -keyout "$runtime/identity.key" \
        -out "$runtime/identity.crt" 2>"$runtime/identity-cert.log"
      exec "$runtime/venv/bin/python" -m uvicorn --app-dir "$e2e_root/support" identity_api:create_app --factory \
        --host 127.0.0.1 --port "$2" --ssl-keyfile "$runtime/identity.key" --ssl-certfile "$runtime/identity.crt"
    fi
    exec "$runtime/venv/bin/python" -m uvicorn --app-dir "$e2e_root/support" foundation_api:create_app --factory --host 127.0.0.1 --port "$2"
    ;;
  preview)
    prepare_frontend
    npm --prefix "$frontend" run build -- --outDir "$runtime/preview-dist" --emptyOutDir
    npm --prefix "$frontend" run build -- "$e2e_root/support/shared-controls" --config "$e2e_root/support/shared-controls/vite.config.mjs" --base /shared-controls/ --outDir "$runtime/preview-dist/shared-controls" --emptyOutDir
    exec npm --prefix "$frontend" run preview -- --host 127.0.0.1 --port "$2" --strictPort --outDir "$runtime/preview-dist"
    ;;
  *) exit 2 ;;
esac
