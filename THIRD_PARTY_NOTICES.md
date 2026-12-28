# Third-Party Notices

Este projeto utiliza os seguintes componentes e modelos de terceiros:

1. **onnxrt-blood** (`onnxrt/`)
   - Repositório: https://github.com/spinualexandru/onnxrt-blood
   - Engine de inferência ONNX em Blood puro.

2. **Indra OCR Models** (`datalab-to/indra-ocr`)
   - Repositório: https://huggingface.co/datalab-to/indra-ocr
   - Licença: Apache-2.0 (conforme repositório oficial `datalab-to/indra`).
   - Modelos utilizados: `det.onnx`, `rec.onnx`, `order.onnx`, `orient.onnx`, `meta.json`.

3. **PDFium** (`libpdfium.so`)
   - Projeto: https://pdfium.googlesource.com/pdfium/
   - Licença: BSD-3-Clause (Apache-2.0 para componentes aplicáveis).
   - Utilizado via FFI C (`app/pdfium_shim.c`) para leitura da camada de texto, detecção de texto invisível (render mode 3) e renderização de páginas.

4. **Blood Standard Library & Packages (`pkg/image`, `pkg/proto`, `pkg/blas`, `pkg/regex`)**
   - Repositório: https://github.com/anomalyco/blood
