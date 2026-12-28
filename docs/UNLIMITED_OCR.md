# Unlimited-OCR-2 integration

StructuraRAG can optionally use Baidu Unlimited-OCR-2 as a visual OCR engine for pages whose native PDF text layer appears sparse or fragmented. The model is **not** installed as a Python dependency and is not bundled into the desktop application or Vercel function.

## Architecture

1. PyMuPDF extracts the native text and geometry.
2. A lightweight page-quality heuristic detects sparse text layers, replacement characters, and highly fragmented extraction.
3. When `--ocr --ocr-engine unlimited` is selected, flagged pages are rendered at 300 DPI and sent to the configured Unlimited-OCR-2 endpoint.
4. The OCR transcription is kept under its original page number and fed into the existing structure conversion and output pipeline.
5. The manifest records warnings for OCR-processed pages.

This is a fallback, not a claim of perfect extraction. Tables/figures reconstructed from a model transcription should be checked against the original page, especially legal references, identifiers, numbers, and footnotes. The current page-level fallback does not yet reconcile native text and OCR output block-by-block.

## Start an Unlimited-OCR-2 service

Follow the upstream Baidu instructions and run an SGLang server that exposes an OpenAI-compatible `/v1/chat/completions` endpoint. The upstream project documents a CUDA/NVIDIA GPU deployment and a customized SGLang build; this is a separate inference service, not a laptop CPU-only dependency.

## Configure StructuraRAG

PowerShell:

```powershell
$env:STRUCTURARAG_UOCR_BASE_URL = "http://127.0.0.1:10000/v1"
$env:STRUCTURARAG_UOCR_MODEL = "Unlimited-OCR-2"
# Optional if your inference gateway requires authentication:
$env:STRUCTURARAG_UOCR_API_KEY = "your-token"

python Tools_Formatting\convert_pdf_batch.py `
  --input ".\input\document.pdf" `
  --output-dir ".\output" `
  --provider heuristic `
  --ocr `
  --ocr-engine unlimited `
  --overwrite
```

The environment variable `STRUCTURARAG_UOCR_BASE_URL` may point to a remote private inference service. Use HTTPS and authentication for remote endpoints. Confidential PDFs are transmitted to that endpoint; do not send sensitive documents to an untrusted service.

## Existing Tesseract mode

The existing local OCR path remains available:

```powershell
python Tools_Formatting\convert_pdf_batch.py --input ".\input\scanned.pdf" --output-dir ".\output" --provider heuristic --ocr --ocr-engine tesseract
```

No model weights or remote service are required for that mode, but Tesseract and the Indonesian/English language packs must be installed.

## Model and upstream license

The upstream `baidu/Unlimited-OCR` repository currently publishes an MIT license. Its model weights and inference runtime may have their own distribution and hardware requirements; check the model card and upstream release notes before deployment. StructuraRAG's adapter is a separate HTTP client and does not copy Baidu model code.
