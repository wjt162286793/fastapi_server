#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(dirname "$(readlink -f "$0")")"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
INSTALL_DIR="$PROJECT_ROOT/tools/tusd"
TUSD_BIN="$INSTALL_DIR/tusd"
VERSION="2.10.4"
EXPECTED_SHA256="a55e2b9070eb360cbff39dd874090c56ba978126bff39e603e8604a9c916bff0"

read_env_value() {
  local key="$1"
  local default_value="$2"
  local process_value="${!key-}"
  if [[ -n "$process_value" ]]; then
    printf '%s' "$process_value"
    return
  fi

  local file_value=""
  if [[ -f "$PROJECT_ROOT/.env" ]]; then
    file_value="$(sed -n "s/^[[:space:]]*${key}[[:space:]]*=[[:space:]]*//p" "$PROJECT_ROOT/.env" | tail -n 1)"
    file_value="${file_value%\"}"
    file_value="${file_value#\"}"
    file_value="${file_value%\'}"
    file_value="${file_value#\'}"
  fi
  printf '%s' "${file_value:-$default_value}"
}

mkdir -p "$INSTALL_DIR"
if [[ ! -x "$TUSD_BIN" ]]; then
  case "$(uname -m)" in
    x86_64|amd64) ;;
    *) echo "This script currently supports Linux x86_64 only." >&2; exit 1 ;;
  esac

  archive="$(mktemp)"
  extract_dir="$(mktemp -d)"
  trap 'rm -f "$archive"; rm -rf "$extract_dir"' EXIT
  url="https://github.com/tus/tusd/releases/download/v${VERSION}/tusd_linux_amd64.tar.gz"
  echo "Downloading official tusd v${VERSION}..."
  curl --fail --location --silent --show-error "$url" --output "$archive"
  actual_sha256="$(sha256sum "$archive" | awk '{print $1}')"
  if [[ "$actual_sha256" != "$EXPECTED_SHA256" ]]; then
    echo "tusd archive checksum mismatch" >&2
    exit 1
  fi

  tar -xzf "$archive" -C "$extract_dir"
  binary="$(find "$extract_dir" -type f -name tusd -print -quit)"
  if [[ -z "$binary" ]]; then
    echo "tusd binary was not found in the official archive" >&2
    exit 1
  fi
  install -m 0755 "$binary" "$TUSD_BIN"
  trap - EXIT
  rm -f "$archive"
  rm -rf "$extract_dir"
fi

upload_dir="$(read_env_value TUSD_UPLOAD_DIR "$(read_env_value UPLOAD_DIR public/uploadFile)")"
if [[ "$upload_dir" != /* ]]; then
  upload_dir="$PROJECT_ROOT/$upload_dir"
fi
mkdir -p "$upload_dir"

max_size_mb="$(read_env_value UPLOAD_MAX_SIZE_MB 1024)"
max_size_bytes="$((max_size_mb * 1024 * 1024))"
tusd_host="$(read_env_value TUSD_HOST 127.0.0.1)"
tusd_port="$(read_env_value TUSD_PORT 8052)"
base_path="$(read_env_value TUSD_BASE_PATH /fileMode/)"
api_port="$(read_env_value PORT 8051)"
hook_url="$(read_env_value TUSD_HOOK_URL "http://127.0.0.1:${api_port}/fileMode/internal/pre-create")"

echo "Starting tusd at http://${tusd_host}:${tusd_port}${base_path}"
echo "Upload directory: $upload_dir"
proxy_args=()
if [[ "$(read_env_value TUSD_BEHIND_PROXY false)" == "true" ]]; then
  proxy_args+=(-behind-proxy)
fi
exec "$TUSD_BIN" \
  -host "$tusd_host" \
  -port "$tusd_port" \
  -base-path "$base_path" \
  -upload-dir "$upload_dir" \
  -max-size "$max_size_bytes" \
  -hooks-http "$hook_url" \
  -hooks-http-forward-headers Authorization \
  -cors-allow-headers Authorization \
  -disable-download \
  -disable-termination \
  "${proxy_args[@]}"
