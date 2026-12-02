#!/bin/sh
set -eu
NOMAD_TASK_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec sudo python3 "$NOMAD_TASK_DIR/personalisation/reprise/documentation/publier-document-hors-ligne.py"
