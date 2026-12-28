#!/usr/bin/env bash
set -euo pipefail

# Baixa os modelos ONNX oficiais do Indra OCR (datalab-to/indra-ocr) para uso offline.
DEST="${1:-${INDRA_OCR_MODEL_DIR:-$HOME/.local/share/indra-ocr/models}}"
REPO="https://huggingface.co/datalab-to/indra-ocr/resolve/v1.1.0"

mkdir -p "$DEST"
for f in det.onnx rec.onnx order.onnx orient.onnx meta.json; do
    if [[ -f "$DEST/$f" ]]; then
        echo "[ok] $f já existe em $DEST"
    else
        echo "[baixando] $f..."
        curl -fL "$REPO/$f" -o "$DEST/$f"
    fi
done

echo ""
echo "Modelos prontos em: $DEST"
echo "Use: ./app/build/indra ocr-pdf arquivo.pdf --model-dir \"$DEST\" --format md"
