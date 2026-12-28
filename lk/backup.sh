#!/usr/bin/env bash
# Сохраняем совместимость с вызовом sh backup.sh из start.sh.
if [ -z "$BASH_VERSION" ] || shopt -qo posix; then exec bash "$0" "$@"; fi
set -euo pipefail
cd "$(dirname "$0")"
umask 077

directory=.local/backups
keys="$HOME/.config/lk-backup"
cert="$keys/cert.pem"
key="$keys/key.pem"
days=${BACKUP_RETENTION_DAYS:-30}

fail() {
    echo "$1" >&2
    exit 1
}

prepare_keys() {
    # Не заменяем потерянный ключ, иначе старые копии станут нечитаемыми.
    if [[ ! -e "$keys" ]]; then
        [[ -z "$(find "$directory" -name '*.cms' -print -quit)" ]] ||
            fail "Восстановите ключи резервных копий в $keys"
        mkdir -p "$HOME/.config"
        mkdir "$keys"
        openssl req -x509 -newkey rsa:3072 -nodes -days 3650 -subj /CN=lk-backup \
            -keyout "$key" -out "$cert"
    fi
    [[ -s "$cert" && -s "$key" ]] || fail "Проверьте ключ и сертификат в $keys"
}

decrypt() {
    openssl cms -decrypt -binary -inform DER -in "$1" -recip "$cert" -inkey "$key"
}

verify() {
    # Читаем весь архив, чтобы проверить и тег GCM, и данные PostgreSQL.
    decrypt "$1" | docker compose exec -T db pg_restore -e -f /dev/null
}

create_backup() {
    [[ "$days" =~ ^[1-9][0-9]{0,3}$ ]] || fail "Срок хранения должен быть от 1 до 9999 дней"
    mkdir -p "$directory"
    prepare_keys
    local backup="$directory/lk-$(date +%Y%m%d%H%M%S).dump.cms"
    temporary=$(mktemp "$directory/.partial.XXXXXXXX")
    trap 'rm -f "$temporary"' EXIT

    # Открытый дамп проходит только через канал между процессами.
    docker compose exec -T db pg_dump -Fc -U postgres lk |
        openssl cms -encrypt -binary -stream -aes-256-gcm -outform DER \
            -recip "$cert" -keyopt rsa_padding_mode:oaep > "$temporary"
    verify "$temporary"
    ln "$temporary" "$backup"

    # Только после успешной проверки, только архивы ЛК в выделенном каталоге.
    find "$directory" -type f \( -name 'lk-??????????????.dump.cms' -o \
        -name 'before-???-??????????????.dump.cms' \) \
        -mtime "+$((days - 1))" ! -name "$(basename "$backup")" -delete
    echo "$backup"
}

restore_backup() {
    local archive="$1" database="$2"
    [[ "$database" =~ ^restore_[a-z0-9_]{1,48}$ ]] || fail "Нужно имя вида restore_check"
    verify "$archive"
    # createdb завершится ошибкой, если база уже существует.
    docker compose exec -T db createdb -U postgres "$database"
    decrypt "$archive" | docker compose exec -T db pg_restore -1 -U postgres -d "$database"
    docker compose run --rm -T manage python -m app.workers.maintenance replay-deletions "$database"
}

case "${1:-create}" in
    create) create_backup ;;
    verify) verify "${2:?Укажите путь к архиву}" ;;
    restore) restore_backup "${2:?Укажите путь к архиву}" "${3:?Укажите новую базу}" ;;
    *) fail "Использование: sh backup.sh [create|verify архив|restore архив restore_имя]" ;;
esac
