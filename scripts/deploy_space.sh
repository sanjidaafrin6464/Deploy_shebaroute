#!/bin/sh
# Upload the committed code + trained model to a Hugging Face Space. Usage: scripts/deploy_space.sh USER/shebaroute
set -eu
SPACE="${1:?Usage: scripts/deploy_space.sh USER/shebaroute}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HF="$ROOT/.venv/bin/hf"
MODEL="$ROOT/backend/models/speciality_biomedbert"
[ -f "$MODEL/config.json" ] || { echo "Missing trained model in $MODEL"; exit 1; }
STAGE="$(mktemp -d)"; trap 'rm -rf "$STAGE"' EXIT
git -C "$ROOT" archive HEAD | tar -x -C "$STAGE"
cp "$ROOT/deploy/space_README.md" "$STAGE/README.md"
mkdir -p "$STAGE/backend/models"
cp -R "$MODEL" "$STAGE/backend/models/"
rm -rf "$STAGE/training" "$STAGE/evaluation" "$STAGE/node_modules"
"$HF" upload "$SPACE" "$STAGE" . --repo-type space --commit-message "Deploy $(git -C "$ROOT" rev-parse --short HEAD)"
echo "Uploaded. Build progress: https://huggingface.co/spaces/$SPACE"
