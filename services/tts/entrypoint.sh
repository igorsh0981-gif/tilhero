#!/bin/sh
# Точка входа образа tts (ревью бэкенда спринта 11, 🟡2; DEPLOYMENT §17). Тома Railway монтируются владельцем root, а
# tts работает от непривилегированного пользователя app (UID 10001): без этого шага каталог постоянного хранилища
# озвучки узбекского (TTS_UZ_STORE_DIR, том /data/tts) недоступен на запись — `uz_store: error`, прогрев невозможен.
# Поэтому контейнер стартует от root только на время подготовки тома: каталог хранилища создаётся и передаётся app
# (вместе с файлами, оставшимися от запуска с другим владельцем), затем процесс сервиса запускается от app (setpriv из
# util-linux, без новых привилегий) — синтез и разбор недоверенного аудио (Whisper, ffmpeg) идут без root.
# RAILWAY_RUN_UID=0 у tts не задаётся (он оставил бы весь сервис под root).
# Владелец меняется только у каталога под /data/ (там монтируется том): ошибочный TTS_UZ_STORE_DIR вроде «/» или
# «/app» не приводит к смене владельца системных файлов — tts стартует, хранилище будет `error` (как без тома).
# Сбой подготовки тома не роняет сервис: английский и китайский работают, `uz_store` покажет `error`.
# Запуск не от root (docker run --user, локальный стенд) — сразу сервис.
set -eu

if [ "$(id -u)" != "0" ]; then
  exec "$@"
fi

APP_UID="$(id -u app 2>/dev/null || echo 10001)"
APP_GID="$(id -g app 2>/dev/null || echo 10001)"

prepare_store() {
  dir="$1"
  case "$dir" in
    /data/?*) ;;
    *) echo "tts entrypoint: store dir is not under /data/ — owner not changed" >&2; return 0 ;;
  esac
  case "$dir" in
    *..*) echo "tts entrypoint: store dir must not contain '..' — owner not changed" >&2; return 0 ;;
  esac
  mkdir -p "$dir"
  chown "$APP_UID:$APP_GID" "$dir"
  chmod 0750 "$dir"
  # файлы и каталоги от прежних запусков с другим владельцем (например, под RAILWAY_RUN_UID=0); ссылки — не по ним
  find "$dir" -xdev \( ! -user "$APP_UID" -o ! -group "$APP_GID" \) -exec chown -h "$APP_UID:$APP_GID" {} +
}

STORE_DIR="${TTS_UZ_STORE_DIR:-${TTS_STORE_DIR:-}}"
if [ -n "$STORE_DIR" ]; then
  prepare_store "$STORE_DIR" || echo "tts entrypoint: store dir not prepared — uz_store will report error" >&2
fi

export HOME=/home/app USER=app LOGNAME=app
exec setpriv --reuid="$APP_UID" --regid="$APP_GID" --clear-groups --no-new-privs -- "$@"
