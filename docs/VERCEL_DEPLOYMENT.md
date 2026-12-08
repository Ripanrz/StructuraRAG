# Deploy StructuraRAG to Vercel

StructuraRAG runs its FastAPI/PyMuPDF conversion pipeline as a synchronous Python Function. The local app retains its SQLite job queue; Vercel uses a stateless conversion route with Private Vercel Blob for large file transfer.

## Vercel capabilities

- PDF → DOCX, DSL TXT, RAG JSONL chunks, and manifest.
- Rule-Based mode without any AI API key.
- AI Lokal via a reachable HTTPS Ollama/OpenAI-compatible endpoint.
- DOCX or RAG Bundle ZIP output.
- Direct browser upload to **Private Vercel Blob**, with a maximum PDF size of **100 MiB (104,857,600 bytes)**.
- Five-minute signed download URLs for private output files.
- Authenticated upload-token and download-token endpoints.

The 100 MiB value is the maximum accepted PDF file size by this application's Blob path. It is not an increase to the Vercel Function request-body limit, and it does not guarantee that a PDF of that size can finish processing within the Function's time or memory budget.

## 1. Connect a Private Vercel Blob store

1. Open Vercel Dashboard → your StructuraRAG project → Storage.
2. Create a Blob store.
3. Configure the store with **Private** access.
4. Connect it to the StructuraRAG project and select the deployment environments that need it.
5. Confirm the project is authorized to write to that store.

The SDK can use a static BLOB_READ_WRITE_TOKEN or the Vercel runtime OIDC token injected in the x-vercel-oidc-token request header. Do not expose either credential to the browser or commit it to Git.

## 2. Configure project environment variables

Open Vercel → Project → Settings → Environment Variables.

Enable **Automatically expose System Environment Variables** so the app receives VERCEL=1, VERCEL_URL, and the other Vercel deployment values.

| Variable | Value | Purpose |
|---|---|---|
| STRUCTURARAG_ACCESS_PASSWORD | Long, unique password | Required to enable direct Blob upload and signed-download routes |
| STRUCTURARAG_ACCESS_USERNAME | structurarag or your own username | Optional; defaults to structurarag |
| STRUCTURARAG_ALLOWED_HOSTS | Extra custom hostnames, comma-separated | Optional; only if additional aliases are not covered by Vercel system variables |
| BLOB_READ_WRITE_TOKEN | Vercel-provided store token, if using static credentials | Private Blob read/write access |
| STRUCTURARAG_VERCEL_BLOB_MAX_UPLOAD_BYTES | 104857600 | Application Blob upload cap; hard-capped at 100 MiB |
| STRUCTURARAG_VERCEL_DIRECT_UPLOAD_BYTES | 4194304 | Legacy Function multipart fallback cap; hard-capped at 4 MiB |
| STRUCTURARAG_VERCEL_CONVERT_TIMEOUT | 240 | Conversion subprocess timeout in seconds |
| STRUCTURARAG_PAGES_PER_CALL | 1 | Page batch passed to converter; recommended starting point |

With OIDC-based Private Blob access, the Vercel runtime injects a short-lived x-vercel-oidc-token request header. The Node and Python Blob routes use this header when no static BLOB_READ_WRITE_TOKEN is supplied.

The application's HTTP Basic Authentication password is required for Blob operations even if Vercel also provides OIDC. Keep it only in Vercel Environment Variables. Never put it in the HTML, TypeScript bundle, repository, or .env.example.

## 3. How a 100 MiB PDF is uploaded and processed

When /api/health confirms blob_upload_available: true, the UI takes this path:

1. The browser asks /api/structurarag-blob-upload for a short-lived upload token.
2. The Node.js route verifies Basic Auth, the request origin/host, the structurarag-input/ prefix, and the .pdf suffix.
3. The token permits only PDF MIME types and files no larger than 100 MiB.
4. The browser uploads directly to Private Vercel Blob. The PDF bytes do not pass through the Python Function request body.
5. The browser sends only a small JSON payload—Blob pathname, source filename, provider, and output choice—to /api/convert-blob.
6. The Python Function downloads the private PDF as a stream into temporary storage, checks the 100 MiB limit and %PDF- signature, and runs the existing converter.
7. DOCX or RAG Bundle ZIP is uploaded back to Private Blob. The browser asks /api/structurarag-blob-download for a signed GET URL scoped to that output object.
8. The output link is valid for **five minutes**. The uploaded input PDF is deleted after output creation succeeds.

The browser never receives a Blob read/write token. It receives only a short-lived upload token and, after conversion, a signed link to one private output object.

### Why the old upload endpoint remains 4 MiB

Vercel's standard Function request-body limit is approximately **4.5 MB**. Increasing FastAPI's MAX_UPLOAD_BYTES cannot override the platform's request-body limit. The old /api/convert multipart route therefore remains capped at 4 MiB for small-file fallback. The new 100 MiB path uses direct browser-to-Blob upload and sends only metadata to the Function.

If Private Blob or the application password is not configured, /api/health reports the 4 MiB fallback and the UI does not advertise the 100 MiB path.

## 4. Runtime, memory, and processing limits

vercel.json configures the Python Function with maxDuration: 300. The conversion subprocess uses a default timeout of 240 seconds, capped below the Function limit.

Input PDFs are streamed from Blob to temporary disk, avoiding a full 100 MiB source-file allocation in Python memory. The generated RAG Bundle ZIP is also built on disk and the output is streamed to Blob.

However, PyMuPDF extraction, table/image analysis, DOCX generation, and optional OCR consume resources based on page count, images, and document layout. Therefore:
- a text-based 100 MiB PDF may be much easier to process than a 100 MiB scanned PDF;
- OCR-heavy documents, very large page counts, complex layouts, and batch processing may exceed the Function time or memory budget;
- a 100 MiB upload cap is not a claim that every 100 MiB file will convert successfully.

For those workloads, use a durable queue and an external worker (for example, a separate container or worker service) with Private Blob as object storage. This is the correct next step for high-volume or production-grade ingestion.

## 5. Data retention and privacy

- Input PDFs are deleted from Private Blob after the output is successfully saved.
- If a conversion fails before cleanup, the input Blob may remain. Remove it through the Vercel Blob dashboard.
- Output DOCX/ZIP objects remain in Private Blob until manually deleted. The signed URL expiring does not delete the output object.
- Storage and transfer may be billable under the Vercel account's plan.
- This synchronous Vercel path does not retain a persistent job history.

## 6. Verify that the 100 MiB path is active

After connecting Private Blob, configuring the application password, and redeploying, open:

- https://YOUR-PROJECT.vercel.app/
- https://YOUR-PROJECT.vercel.app/api/health

Expected health fields:

- runtime: vercel
- blob_upload_available: true
- max_upload_bytes: 104857600
- blob_max_upload_bytes: 104857600

The UI should display **100 MiB · Private Blob**. If it still displays 4 MiB, check:
- Private Blob is connected to the correct project and deployment environment;
- BLOB_READ_WRITE_TOKEN exists, or the Vercel OIDC token header is being injected;
- STRUCTURARAG_ACCESS_PASSWORD is set;
- the project has been redeployed after changing its settings.

## 7. AI Lokal on Vercel

Vercel cannot reach 127.0.0.1:11434 on your laptop. A hosted Function runs remotely. To use AI Lokal, run Ollama or another OpenAI-compatible server on a host reachable over HTTPS.

Example environment variables:

- STRUCTURARAG_LOCAL_AI_BASE_URL=https://YOUR-SECURE-MODEL-HOST/v1
- STRUCTURARAG_LOCAL_AI_MODEL=qwen2.5:7b-instruct
- STRUCTURARAG_LOCAL_AI_API_KEY=... if the gateway requires a bearer token

Do not expose an unauthenticated Ollama service to the public internet.

## 8. Build and deploy

Vercel uses npm run build:vercel to bundle the browser-side @vercel/blob/client helper. Python dependencies, including the official vercel Python SDK, are installed from the root requirements.txt.

Local setup remains:

~~~powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn webapp.app:app --host 127.0.0.1 --port 8000
~~~

For Vercel CLI deployment:

~~~bash
npm install
npm run build:vercel
vercel --prod
~~~

You can also connect the GitHub repository in Vercel for automatic preview and production deployments.

## Troubleshooting

| Symptom | Likely reason | Action |
|---|---|---|
| UI still shows 4 MiB | Private Blob or app password is unavailable | Connect Private Blob, set STRUCTURARAG_ACCESS_PASSWORD, and redeploy |
| Upload-token route returns 401 | Basic Auth session is missing or invalid | Reload and authenticate to the app |
| Upload-token route returns 503 | No usable Blob token/OIDC context | Verify store connection and Vercel system environment settings |
| Upload rejected above 100 MiB | Per-file cap reached | Reduce PDF size or use a separate ingestion/worker service |
| 413 on /api/convert | File sent through Function request body | Use the direct Private Blob path shown by the UI |
| 504 during conversion | PDF exceeded the synchronous runtime budget | Use an external worker |
| Signed URL expired | Five-minute download URL has expired | Rerun the download-link request or repeat the conversion if required |
| AI Lokal unavailable | Model endpoint is not reachable from Vercel | Configure a secure HTTPS model endpoint |

