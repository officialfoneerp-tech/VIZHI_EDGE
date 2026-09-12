#!/usr/bin/env bash
# Assembles the static site: each page's body is stitched between the shared
# header and footer, with __ROOT__ rewritten for the page's directory depth.
set -euo pipefail
cd "$(dirname "$0")"

# Stamp the stylesheet URL with a content hash so a long browser cache can be
# used without visitors being stuck on an old stylesheet after a deploy.
CSSV="$(md5sum style.css | cut -c1-8)"
echo "  css version: $CSSV"

build() {
  local out="$1" title="$2" root="$3" body="$4"
  {
    sed -e "s|__TITLE__|${title}|g" -e "s|__ROOT__|${root}|g" -e "s|__CANONICAL__|${out}|g" _head.part
    cat "$body"
    sed -e "s|__ROOT__|${root}|g" _foot.part
  } > "$out"
  echo "  built $out"
}

for f in body/*.html; do
  name="$(basename "$f" .html)"
  title="$(head -1 "$f" | sed -n 's|<!--title:\(.*\)-->|\1|p')"
  [ -z "$title" ] && title="VIZHI EDGE"
  case "$name" in
    legal-*) build "legal/${name#legal-}.html" "$title" "../" "$f" ;;
    *)       build "${name}.html"              "$title" "/"   "$f" ;;
  esac
done

# Version every stylesheet reference, including hand-written pages like index.html
for f in *.html legal/*.html; do
  [ -f "$f" ] || continue
  sed -i -E "s|(href=\"[^\"]*style\.css)(\?v=[a-f0-9]+)?\"|\1?v=${CSSV}\"|g" "$f"
done
echo "  stamped ${CSSV} into all pages"
echo "done."
