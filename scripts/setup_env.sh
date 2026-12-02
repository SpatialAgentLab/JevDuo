#!/usr/bin/env bash
# Create an isolated shared-storage dev environment, preserving existing environments.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENVIRONMENT="${JEVDUO_ENV:-$ROOT/.venv}"
[ ! -e "$ENVIRONMENT" ] || { echo "环境已存在，请用 JEVDUO_ENV 指定新目录: $ENVIRONMENT" >&2; exit 2; }
[ -f "$ROOT/src/jevduo/__init__.py" ] && [ -f "$ROOT/requirements.lock" ] || {
  echo "缺少 Harness 源码或锁定清单" >&2; exit 2;
}
UV=(uv tool run --from 'uv>=0.13.6' uv)
export UV_LINK_MODE=copy
export UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-$ROOT/python}"
INTERPRETER="${JEVDUO_PYTHON:-$(readlink -f "$ROOT/venv/bin/python" 2>/dev/null || true)}"
if [ -z "$INTERPRETER" ] || [ ! -f "$INTERPRETER" ]; then
  "${UV[@]}" python install 3.12
  INTERPRETER="$("${UV[@]}" python find 3.12)"
fi
case "$(readlink -f "$INTERPRETER")" in /mnt/*) ;; *)
  echo "解释器必须在共享存储，可用 JEVDUO_PYTHON 指定: $INTERPRETER" >&2; exit 2 ;;
esac
"${UV[@]}" venv --python "$INTERPRETER" "$ENVIRONMENT"
"${UV[@]}" pip install --python "$ENVIRONMENT/bin/python" -r "$ROOT/requirements.lock"
"${UV[@]}" pip install --python "$ENVIRONMENT/bin/python" --no-deps -e "${CUA_CONTRACTS_SOURCE:-$ROOT/../JevDuo-infra/packages/cua-contracts}" -e "$ROOT"
"$ENVIRONMENT/bin/python" -m jevduo --help
