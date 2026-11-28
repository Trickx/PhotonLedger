#!/bin/sh
# Copies the notes made from the astroblogy gallery (scripts/gallery-notes/<folder>/Notizen.md) into the
# matching session or target folders of the archive, where PhotonLedger shows them as notes.
#
#   sh scripts/copy_gallery_notes.sh            # only shows what would be copied
#   sh scripts/copy_gallery_notes.sh --apply    # copies (never overwrites an existing Notizen.md/notes.md)
#
#   SRC      folder with the notes  (default: scripts/gallery-notes next to this script)
#   ARCHIVE  archive root           (default: /Volumes/Multimedia/Astro)
#
# Not copied: ngc-7380-wizard-nebula (NGC 7380 is not in the archive).
# Folders are not created: a missing target/session folder is reported.
set -eu

SRC="${SRC-$(cd "$(dirname "$0")" && pwd)/gallery-notes}"
ARCHIVE="${ARCHIVE-/Volumes/Multimedia/Astro}"
APPLY=0
[ "${1:-}" = "--apply" ] && APPLY=1

[ -d "$ARCHIVE" ] || { echo "Archiv nicht gefunden: $ARCHIVE" >&2; exit 1; }
[ -d "$SRC" ] || { echo "Quelle nicht gefunden: $SRC" >&2; exit 1; }

cd "$SRC"
find . -name Notizen.md | sed 's|^\./||' | sort | while IFS= read -r rel; do
    dir=$(dirname "$rel")
    dest="$ARCHIVE/$dir"
    if [ ! -d "$dest" ]; then echo "KEIN ORDNER $dir"; continue; fi
    # PhotonLedger reads Notizen.md or notes.md in any case - an existing one of either is kept
    have=$(find "$dest" -maxdepth 1 -type f \( -iname notizen.md -o -iname notes.md \) | head -n 1)
    if [ -n "$have" ]; then echo "VORHANDEN $have"; continue; fi
    if [ "$APPLY" = 1 ]; then
        cp -n "$rel" "$dest/Notizen.md"
        echo "KOPIERT  $dir/Notizen.md"
    else
        echo "WÜRDE    $dir/Notizen.md"
    fi
done
[ "$APPLY" = 1 ] || echo "Nur Vorschau. Mit --apply kopieren."
