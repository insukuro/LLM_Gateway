#!/bin/sh
# Отдельная проверяемая копия для обновления или переноса локальной БД.
set -euC
cd "$(dirname "$0")"
umask 077
mkdir -p .local
backup=".local/lk-$(date +%Y%m%d%H%M%S).dump"
docker compose exec -T db pg_dump -Fc -U postgres lk > "$backup"
docker compose exec -T db pg_restore -l < "$backup" >/dev/null
echo "$backup"
