# indra-blood

Port híbrido do pipeline de OCR **Indra** (`datalab-to/indra`) para a linguagem **Blood** (`0.0.25`), mantendo os modelos ONNX originais e integrando **PDFium** via FFI C e **onnxrt-blood** para inferência CPU inteiramente em Blood (sem Python em runtime).

## Arquitetura

- **Inferência ONNX em Blood puro:** [`onnxrt/`](onnxrt/) (`spinualexandru/onnxrt-blood`, todos os modelos em IR 8 / opset 17 suportados sem FFI para `onnxruntime`).
- **Pré-processamento & Visão em Blood puro:** [`app/src/preproc.blood`](app/src/preproc.blood) + [`app/src/det_post.blood`](app/src/det_post.blood) (decodificação via `pkg/image`, grayscale, resize bilinear, padding múltiplo de 32, connected components 4-vizinhos, rotação 90°/180°/270°).
- **Vocabulário & CTC:** [`app/src/vocab.blood`](app/src/vocab.blood) (parser `meta.json` e decodificação CTC greedy).
- **PDFium via FFI C:** [`app/pdfium_shim.c`](app/pdfium_shim.c) + [`app/src/pdf.blood`](app/src/pdf.blood) (`libpdfium.so`):
  - Leitura da camada de texto digital;
  - Detecção de texto invisível (`FPDF_TEXTRENDERMODE_INVISIBLE` / render mode 3 > 5%);
  - Detecção de RTL visual (> 25%) e caracteres inválidos (> 0.5%);
  - Renderização de páginas escaneadas a 200 DPI + suporte a `--senha`;
  - Detecção de orientação com `orient.onnx` e retry por confiança média.
- **Ordenação, Tabelas e Saída:** [`app/src/layout.blood`](app/src/layout.blood):
  - Reordenação de leitura pelo grafo `a` de `order.onnx`, classificação de blocos (`cls`) e agrupamento (`same`);
  - Montagem de tabelas HTML (`<table><tr><td>...`) agrupadas por centro vertical e ordenadas por `x0`;
  - Saída em texto puro, Markdown (`--md` / `--format md`) ou JSONL (`--json` / `--format json`) compatível com o contrato do oráculo Python (`file`, `page`, `source`, `rotation`, `note`, `lines` com `box`/`text`/`conf`, `markdown`, `blocks`).

## Pré-requisitos

- **Blood `0.0.25`** (`~/.blood/bin/blood`)
- **PDFium** instalado no sistema (`/usr/lib/libpdfium.so` e headers em `/usr/include/pdfium/`)
- **Clang** (para linkar o shim FFI)

## Instalação dos Modelos (Offline)

```bash
./scripts/install_models.sh
```

Isso baixa `det.onnx`, `rec.onnx`, `order.onnx`, `orient.onnx` e `meta.json` para `~/.local/share/indra-ocr/models` (ou para o diretório passado como argumento / `INDRA_OCR_MODEL_DIR`).

## Compilação

```bash
export PATH="$HOME/.blood/bin:$PATH"
blood pkg update
cd app
blood build -o build/indra
```

## Uso (CLI)

```bash
# Inspecionar assinaturas de um modelo ONNX
./app/build/indra inspect /caminho/para/det.onnx

# OCR em imagem (text | md | json)
./app/build/indra ocr-imagem pagina.png --model-dir ~/.local/share/indra-ocr/models --format md
./app/build/indra ocr-imagem pagina.png --model-dir ~/.local/share/indra-ocr/models --format json

# OCR / extração híbrida em PDF
./app/build/indra ocr-pdf documento.pdf --model-dir ~/.local/share/indra-ocr/models --format md
./app/build/indra ocr-pdf documento.pdf --model-dir ~/.local/share/indra-ocr/models --format json --mode auto
./app/build/indra ocr-pdf protegido.pdf --senha "segredo" --max-pages 10 --dpi 200 --format json
```

### Opções do `ocr-pdf`
- `--model-dir <dir>`: pasta contendo `det.onnx`, `rec.onnx`, `order.onnx`, `orient.onnx` e `meta.json`.
- `--format text|md|json` (ou `--md`, `--json`): formato de saída (JSONL por página, igual ao `indra-ocr`).
- `--mode auto|ocr|text`: `auto` (padrão) usa camada de texto confiável e faz OCR no restante; `ocr` força OCR; `text` força camada de texto.
- `--senha <pw>`: senha para PDFs protegidos.
- `--max-pages N`: limita a quantidade de páginas processadas.
- `--dpi F`: resolução de renderização PDFium (padrão: `200`).

## Contrato JSONL por Página

```json
{
  "file": "documento.pdf",
  "page": 0,
  "source": "text | ocr | hybrid | error",
  "rotation": 0,
  "note": "text-layer | invisible text (render mode 3) | no trusted text layer | order=model",
  "lines": [
    {"box": [x0, y0, x1, y1], "text": "...", "conf": 0.99}
  ],
  "markdown": "...",
  "blocks": [
    {"label": "Section-Header | Text | List-Group | Table", "bbox": [x0, y0, x1, y1], "text": "..."}
  ]
}
```

## Benchmark (Cold Start + Inferência CPU)

Medição em 3 execuções consecutivas (incluindo carga dos modelos e startup do processo):

| Caso | `indra-blood` | `indra-ocr` (Python) |
| --- | --- | --- |
| `ocr-imagem` (PNG 800x240) | **1.83 s** min (2.16 s média) | 3.53 s min (4.32 s média) |
| `ocr-pdf` (2 págs: 1 digital + 1 scan) | **2.13 s** min (3.65 s média) | 6.06 s min (7.77 s média) |
| PDF digital 50 páginas | **5.66 s** total (~113 ms/pág) | — |

## Gaps Conhecidos / Escopo Futuro

- Modelos de matemática (`mathcls.onnx`, `math_enc.onnx`, `math_dec_*.onnx`) e roteamento multi-script (`script.onnx`, `rec_cjk.onnx`, `rec_rtl.onnx`, `rec_world.onnx`) não foram incluídos nesta versão base.
- Requer `libpdfium.so` instalada no sistema (`ldd` mostra dependência dinâmica padrão de sistema Linux/Arch).

## Licenças

Este projeto é distribuído sob licença **MIT** ([LICENSE](LICENSE)). Veja [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) para atribuições dos modelos (`datalab-to/indra-ocr`, Apache-2.0), `onnxrt-blood` e `PDFium`.
