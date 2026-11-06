#!/usr/bin/env bash
# Usage: render.sh [--mode gfm|artifact|html] [--out PATH] [--name "Page name"] [PLAN.md] ["subtitle"] ["eyebrow"]
#   gfm       print the plan as plain GFM on stdout (house constructs down-converted)
#   artifact  write an Artifact page fragment (no doctype/html/head/body) to --out
#   html      write a standalone page to --out and open it in the browser (default)
set -euo pipefail

dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mode=html
out=
name_override=
pos=()
while [ $# -gt 0 ]; do
  case "$1" in
    --mode) mode="$2"; shift 2 ;;
    --mode=*) mode="${1#*=}"; shift ;;
    --out) out="$2"; shift 2 ;;
    --out=*) out="${1#*=}"; shift ;;
    --name) name_override="$2"; shift 2 ;;
    --name=*) name_override="${1#*=}"; shift ;;
    *) pos+=("$1"); shift ;;
  esac
done
set -- "${pos[@]+"${pos[@]}"}"

case "$mode" in gfm|artifact|html) ;; *) echo "render-plan-html: unknown mode '$mode'" >&2; exit 1 ;; esac

src="${1:-}"
if [ -z "$src" ]; then
  src="$(ls -t "$HOME"/.claude/plans/*.md 2>/dev/null | head -1 || true)"
fi
if [ -z "$src" ] || [ ! -f "$src" ]; then
  echo "render-plan-html: no plan file found (pass a path, or put one in ~/.claude/plans/)" >&2
  exit 1
fi
command -v pandoc >/dev/null || { echo "render-plan-html: pandoc not installed" >&2; exit 1; }

from=gfm+attributes+bracketed_spans+fenced_divs+definition_lists+task_lists

if [ "$mode" = gfm ]; then
  pandoc -f "$from" -t gfm --wrap=none --lua-filter "$dir/gfm.lua" "$src"
  exit 0
fi

title="$(grep -m1 '^# ' "$src" | sed 's/^# //' || true)"
base="$(basename "$src" .md)"
[ -n "$title" ] || title="$base"
sub="${2:-}"
eyebrow="${3:-Plan · $base}"
pagetitle="${name_override:-$title}"
out="${out:-/tmp/$base.html}"

if [ "$mode" = artifact ]; then
  template="$dir/page.html"
else
  template="$dir/standalone.html"
fi

sed '0,/^# /{/^# /d;}' "$src" \
  | pandoc -f "$from" -t html5 -s \
      --template "$template" \
      --lua-filter "$dir/html.lua" \
      --toc --toc-depth=2 \
      -H "$dir/style.html" \
      --metadata title="$title" \
      --metadata pagetitle="$pagetitle" \
      ${sub:+--metadata subtitle="$sub"} \
      --metadata eyebrow="$eyebrow" \
      -o "$out"

echo "wrote $out"
[ "$mode" = html ] || exit 0

opener="$(command -v xdg-open || command -v wslview || command -v open || true)"
if [ -n "$opener" ]; then
  "$opener" "$out" >/dev/null 2>&1 &
  disown 2>/dev/null || true
  echo "opened in browser"
else
  echo "no opener found - open manually: $out"
fi
