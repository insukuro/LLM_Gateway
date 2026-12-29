#!/bin/sh
# При повторном запуске сохраняем настройки, учётные записи и историю.
set -euC
cd "$(dirname "$0")"
umask 077

create_env() {
    # Режим noclobber (set -C) запрещает перезапись существующего файла с секретами.
    sed -e "s/^PAYLOAD_HMAC_KEY=.*/PAYLOAD_HMAC_KEY=$(openssl rand -hex 32)/" \
        -e "s/^CURSOR_KEY=.*/CURSOR_KEY=$(openssl rand -hex 32)/" \
        -e "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(openssl rand -hex 24)/" \
        -e "s/^APP_PASSWORD=.*/APP_PASSWORD=$(openssl rand -hex 24)/" \
        -e "s/^ROUTER_TOKEN=.*/ROUTER_TOKEN=$(openssl rand -hex 24)/" .env.example > .env
}

create_certificate() {
    mkdir -p .tls
    openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj '/CN=localhost' \
        -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1' \
        -keyout .tls/key.pem -out .tls/cert.pem
}

sql() {
    docker compose exec -T db psql -X -U postgres -d lk -At -v ON_ERROR_STOP=1 -c "$1"
}

migrate_database() {
    current=""
    # Для пустой базы резервная копия не нужна.
    if [ -n "$(sql "SELECT to_regclass('public.alembic_version')")" ]; then
        current=$(sql 'SELECT version_num FROM alembic_version')
        latest=$(docker compose run --rm -T manage alembic heads)
        if [ "$current" != "${latest%% *}" ]; then
            sh backup.sh
        fi
    fi
    docker compose run --rm -T manage
    # У старых баз ещё не было журнала удалений. Создаём первую пригодную
    # для автоматического восстановления копию до запуска новой версии API.
    case "$current" in
        001|002|003|004)
            docker compose run --rm -T manage python -m app.workers.maintenance flush-deletions
            sh backup.sh
            ;;
    esac
}

create_admin() {
    mkdir -p .local
    password=$(openssl rand -hex 20)
    printf 'admin\n%s\n' "$password" > .local/admin.txt
    docker compose run --rm -T manage python -m app.workers.maintenance bootstrap < .local/admin.txt
    echo "Данные для первого входа сохранены в .local/admin.txt"
}

# Вспомогательные действия можно выполнить отдельно, без полного запуска.
case "${1:-start}" in
    configure)
        create_env
        create_certificate
        exit 0
        ;;
    cert) create_certificate; exit 0 ;;
    local-admin) create_admin; exit 0 ;;
    start) ;;
    *) echo "Использование: sh start.sh [configure|cert|local-admin]" >&2; exit 2 ;;
esac

if [ ! -f .env ]; then
    create_env
fi

renew=no
if [ ! -s .tls/key.pem ] ||
    ! openssl x509 -checkend 3600 -noout -in .tls/cert.pem >/dev/null 2>&1; then
    create_certificate
    renew=yes
fi

docker compose build api ocr
docker compose up -d --wait db cache
migrate_database
docker compose up -d --no-build

if [ "$renew" = yes ]; then
    docker compose restart api
fi
if [ "$(sql 'SELECT count(*) FROM users')" = 0 ]; then
    create_admin
fi

curl --silent --show-error --fail --retry 12 --retry-delay 1 --retry-all-errors \
    --cacert .tls/cert.pem https://localhost:8443/health/live
printf '\n'
# Берём режим запущенного API, даже если его переопределили вне .env.
docker compose exec -T api python -c 'from app.core.settings import Settings; print("DEMO=" + Settings().demo)'
printf 'Swagger UI  https://localhost:8443/docs\n'
