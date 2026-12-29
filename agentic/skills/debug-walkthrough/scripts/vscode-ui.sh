#!/usr/bin/env bash
# Drives the browser VS Code tab (an Orca page id) so its screenshots read well in a video. ORCA picks the CLI.
# usage: vscode-ui.sh layout <page> | watch <page> (--plan <plan.json> | <expr>...) | shot <page> <out.png>
set -euo pipefail

O="${ORCA:-${ORCA_CLI_COMMAND:-orca}}"
CMD="${1:?usage: vscode-ui.sh layout|watch|shot <page> ...}"
P="${2:?missing Orca page id}"
shift 2
SIDEBAR_MIN=560

run_command() {
  "$O" keypress --page "$P" --key F1 --json >/dev/null; sleep 0.6
  "$O" type --page "$P" --input "$1" --json >/dev/null; sleep 0.8
  "$O" keypress --page "$P" --key Enter --json >/dev/null; sleep 0.8
}

sidebar_width() {
  "$O" eval --page "$P" --expression "Math.round(document.querySelector('.part.sidebar')?.getBoundingClientRect().width ?? 0)" --json \
    | grep -oE '"result": "?[0-9]+' | grep -oE '[0-9]+$'
}

drag() {
  local y=$1 x0=$2 x1=$3
  "$O" mouse move --page "$P" --x "$x0" --y "$y" --json >/dev/null; sleep 0.6
  "$O" mouse down --page "$P" --x "$x0" --y "$y" --json >/dev/null; sleep 0.2
  for x in $((x0 + 20)) $((x0 + 100)) $((x0 + 200)) $((x0 + 300)) "$x1"; do
    "$O" mouse move --page "$P" --x "$x" --y "$y" --json >/dev/null; sleep 0.05
  done
  "$O" mouse up --page "$P" --x "$x1" --y "$y" --json >/dev/null; sleep 0.5
}

widen_sidebar() {
  # The sash sits right of the side bar, and the activity bar adds about 48px. Its exact x varies, so retry.
  local w
  for _ in 1 2 3 4; do
    w=$(sidebar_width || echo 0)
    [[ "${w:-0}" -ge "$SIDEBAR_MIN" ]] && return
    drag 700 $((${w:-0} + 48)) 660
  done
  echo "side bar is still ${w:-?}px wide; drag its edge by hand" >&2
}

case "$CMD" in
  layout)
    "$O" viewport --page "$P" --width 1920 --height 1080 --json >/dev/null
    run_command "View: Close Secondary Side Bar"
    run_command "View: Show Run and Debug"
    widen_sidebar
    ;;
  watch)
    if [[ "${1:-}" == "--plan" ]]; then
      plan="${2:?missing plan path}"
      exprs=()
      while IFS= read -r line; do [[ -n "$line" ]] && exprs+=("$line"); done \
        < <(python3 "$(dirname "$0")/plan.py" watch "$plan")
      set -- "${exprs[@]}"
    fi
    [[ $# -gt 0 ]] || { echo "no watch expressions given" >&2; exit 1; }
    for expr in "$@"; do
      "$O" click --page "$P" --selector '[aria-label="Add Expression"]' --json >/dev/null \
        || { echo "no 'Add Expression' button: hover the Watch view header once, then retry" >&2; exit 1; }
      sleep 0.5
      "$O" type --page "$P" --input "$expr" --json >/dev/null; sleep 0.3
      "$O" keypress --page "$P" --key Enter --json >/dev/null; sleep 0.5
    done
    ;;
  shot)
    OUT="${1:?missing output path}"
    sleep 1.5
    widen_sidebar
    # Park the mouse where no hover card covers the editor or the variables.
    "$O" mouse move --page "$P" --x 1300 --y 1030 --json >/dev/null; sleep 0.8
    file=$("$O" screenshot --page "$P" --json | grep '"path"' | sed -E 's/.*"path": "([^"]+)".*/\1/')
    mkdir -p "$(dirname "$OUT")"
    cp "$file" "$OUT"
    echo "$OUT"
    ;;
  *)
    echo "unknown command $CMD" >&2; exit 1
    ;;
esac
