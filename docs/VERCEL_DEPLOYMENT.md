# Deploy StructuraRAG to Vercel

StructuraRAG uses a FastAPI Python Function for PDF extraction and a small Node.js Function pair for private Vercel Blob upload/download authorization. Local mode remains unchanged.

## What the Vercel deployment supports

- Rule-Based PDF → DOCX + DSL TXT + RAG JSONL chunks + manifest.
- AI Lokal through a reachable HTTPS Ollama/OpenAI-compatible endpoint.
- DOCX or RAG Bundle (ZIP) outputs.
- Private Vercel Blob uploads up to **100 MiB per PDF** when a private Blob store is connected.
- Short-lived (five-minute) signed download URLs for private outputs.
- HTTP Basic protection for the application and Blob token/download endpoints.

The Vercel path is synchronous. It does not provide a durable job queue or multi-user history. A 100 MiB upload limit does not guarantee that every 100 MiB PDF can finish extraction within the Function time/memory budget; heavily scanned PDFs, large page counts, image-heavy PDFs, or OCR should use a dedicated worker.

## 1. Connect a private Vercel Blob store

1. Open **Vercel → Project → Storage**.
2. Choose **Create Database → Blob**.
3. Set access to **Private** (not Public).
4. Connect the store to this StructuraRAG project and select Production and Preview environments as needed.
5. Confirm Vercel has added **BLOB_READ_WRITE_TOKEN** to the project environment.

Private storage matters because legal/regulatory PDFs and derived DOCX files should not be publicly readable. The browser receives only a short-lived signed GET URL scoped to one output object; the read/write token stays server-side.

## 2. Set required environment variables

Open **Vercel → Project → Settings → Environment Variables**.

Enable **Automatically expose System Environment Variables**.

| Variable | Value | Required |
|---|---|---|
| BLOB_READ_WRITE_TOKEN | Automatically supplied when the private Blob store is connected | Required for 100 MiB direct upload |
| STRUCTURARAG_ACCESS_PASSWORD | Long, unique password | Required for Blob upload/download endpoints |
| STRUCTURARAG_ACCESS_USERNAME | structurarag or your preferred username | Optional |
| STRUCTURARAG_ALLOWED_HOSTS | Comma-separated additional domain names | Only for custom aliases not covered by Vercel system variables |
| STRUCTURARAG_VERCEL_BLOB_MAX_UPLOAD_BYTES | 104857600 | Optional; default and hard cap are 100 MiB |
| STRUCTURARAG_VERCEL_DIRECT_UPLOAD_BYTES | 4194304 | Optional; direct Function fallback remains capped at 4 MiB |
| STRUCTURARAG_VERCEL_CONVERT_TIMEOUT | 240 | Optional; default 240 seconds |
| STRUCTURARAG_PAGES_PER_CALL | 1 | Recommended starting value |

Do not put BLOB_READ_WRITE_TOKEN or the Basic Auth password in frontend JavaScript, source files, GitHub, or .env.example.

## 3. How the 100 MiB path works

The web UI uses this flow when BLOB_READ_WRITE_TOKEN is present:

1. Browser requests a short-lived upload token from /api/structurarag-blob-upload.
2. The Node.js route authenticates the user and issues a token limited to PDF files under the structurarag-input/ prefix and 100 MiB.
3. The browser uploads directly to **private Vercel Blob**. The PDF bytes do not pass through the Python Function request body.
4. /api/convert-blob receives only a small JSON payload containing the Blob pathname and processing options.
5. The Python Function downloads the private Blob as a stream to temporary storage, validates the PDF signature/size, and invokes the existing converter.
6. DOCX or RAG Bundle is uploaded to structurarag-output/ in private Blob.
7. The input PDF is deleted after successful output creation. The browser requests a five-minute signed GET URL for the output.

The browser never receives the Blob read/write token. Upload authorization requires the application's HTTP Basic password.

### Why not simply increase FastAPI's upload setting?

Vercel's standard Function request-body limit is 4.5 MB. The November 20, 2026 public beta raises it to 20 MiB with specific runtime/memory requirements, which is still below 100 MiB. Raising an application constant cannot override the platform's request-body limit. Client-side Blob uploads avoid sending the large file through the Function request body.

The legacy /api/convert multipart endpoint remains available for small files and is capped at 4 MiB. When private Blob is not connected, the UI reports this smaller limit rather than claiming 100 MiB.

## 4. Function limits and processing quality

vercel.json sets index.py to maxDuration 300. The upload Function itself handles only the token exchange; the Python Function still performs extraction and conversion.

The Blob path streams the incoming PDF to disk instead of reading the whole source file into Python memory. PyMuPDF and downstream DOCX generation still consume resources according to page count, images, detected tables, and rendering/OCR workload. A 100 MiB scanned document can be much more expensive than a 100 MiB text-based document.

Use an external worker and durable queue for:
- OCR-heavy scanned documents;
- very large page counts;
- batch submissions;
- conversions that exceed the Function timeout or memory ceiling;
- retries, job status, and durable audit history.

For Blob uploads over 100 MB, Vercel recommends multipart uploads; the browser helper enables multipart mode from 50 MiB so retries work for large files.

## 5. Outputs and data retention

- Uploaded input PDFs are deleted from Blob after a successful conversion.
- If conversion fails before cleanup, the input may remain in private Blob and should be removed through the Vercel Blob dashboard.
- Output DOCX/ZIP objects remain in private Blob so the user can download them. The signed URL expires after five minutes; expiry does not delete the stored object.
- Delete output objects from the Vercel Blob dashboard when they are no longer required. Storage and transfer usage may incur charges according to your Vercel plan.
- The current deployment does not maintain a persistent per-user job history.

## 6. Verify deployment

After deployment, open:
- https://YOUR-PROJECT.vercel.app/
- https://YOUR-PROJECT.vercel.app/api/health

With the private Blob store connected and STRUCTURARAG_ACCESS_PASSWORD set, health should show:
- runtime: vercel
- blob_upload_available: true
- max_upload_bytes: 104857600
- providers.heuristic.available: true

The UI should show **100 MiB · private Blob**. If Blob is not connected, it should report the smaller direct-upload limit instead.

## 7. AI Lokal

Vercel cannot reach 127.0.0.1:11434 on your laptop. A hosted Function runs remotely. Run Ollama or another OpenAI-compatible model server on a host reachable over HTTPS.

Set:
- STRUCTURARAG_LOCAL_AI_BASE_URL=https://YOUR-SECURE-MODEL-HOST/v1
- STRUCTURARAG_LOCAL_AI_MODEL=qwen2.5:7b-instruct
- STRUCTURARAG_LOCAL_AI_API_KEY=... if the gateway requires a bearer token

Do not expose an unauthenticated Ollama port to the public internet.

## 8. Install and deploy

Vercel runs npm run build:vercel to bundle the small browser upload helper from @vercel/blob/client. Python dependencies, including vercel-blob, are installed from the root requirements.txt.

Local setup remains:

~~~powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn webapp.app:app --host 127.0.0.1 --port 8000
~~~

Vercel deploy:

~~~bash
npm install
npm run build:vercel
vercel --prod
~~~

## Troubleshooting

| Symptom | Likely reason | Action |
|---|---|---|
| UI still shows 4 MiB | Private Blob not connected or Blob token unavailable | Create/connect a Private Blob store and redeploy |
| Blob token endpoint returns 503 | BLOB_READ_WRITE_TOKEN or Basic Auth password is absent | Verify Vercel environment variables |
| Blob token endpoint returns 401 | Browser Basic Auth session not active | Reload and sign in to the application |
| Upload rejected above 100 MiB | Per-file limit reached | Reduce PDF size or use a separate ingestion/worker service |
| 413 on legacy /api/convert | File sent through Function request body | Use the direct private Blob path shown by the UI |
| 504 during processing | PDF exceeds synchronous runtime budget | Use a durable external worker |
| Signed download URL expires | Five-minute URL expired | Re-run the download-link request while the page remains open, or rerun the conversion if needed |
| AI Lokal unavailable | Model host not reachable from Vercel | Configure a secure HTTPS endpoint |

