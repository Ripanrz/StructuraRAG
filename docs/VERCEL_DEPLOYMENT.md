# Deploy StructuraRAG to Vercel

This repository contains a Vercel-compatible FastAPI entrypoint. The Vercel deployment uses a separate **stateless request/response path**; it does not use the local SQLite job queue or background thread.

## What works on Vercel today

- Rule-Based PDF conversion (offline from AI providers).
- AI Lokal through an HTTPS Ollama or OpenAI-compatible endpoint reachable by the Vercel Function.
- DOCX returned directly to the browser (default).
- Optional RAG Bundle ZIP containing DOCX, DSL TXT, JSONL chunks, and manifest.
- Optional HTTP Basic protection using a Vercel environment variable.

The following are not yet available on the hosted Vercel path:

- ChatGPT plan OAuth inference. Remote-hosted use requires OpenAI approval and a dedicated persistent OAuth/session implementation.
- Large-document asynchronous jobs and durable job history.
- OCR unless a separately packaged and tested OCR runtime is added.
- Multi-user accounts and per-user document history.

## 1. Deploy from GitHub

1. Push the latest main branch to GitHub.
2. Open the Vercel dashboard and choose **Add New → Project**.
3. Import **Ripanrz/StructuraRAG**.
4. Set the Root Directory to the repository root, shown as a single dot.
5. Keep the repository root as the project root. The repository's vercel.json defines a build command that bundles the browser-side Blob upload helper before deploying the Python Function.
6. Keep the Python version at 3.12 (pinned in .python-version).
7. Deploy.

The project includes:

- index.py: Vercel FastAPI entrypoint.
- requirements.txt: root-level Python dependencies.
- vercel.json: function duration and files required by the converter.
- webapp/app.py: FastAPI application and stateless Vercel conversion route.

## 2. Set environment variables

Open **Vercel → Project → Settings → Environment Variables**.

Before deploying, enable **Automatically expose System Environment Variables** in the project's environment-variable settings. The application relies on Vercel's `VERCEL=1` flag to activate its serverless routes and on the `VERCEL_URL` / `VERCEL_PROJECT_PRODUCTION_URL` values to validate the request host. If these system variables are not exposed, the app can incorrectly start in local-only mode and return 403/404 responses.

Recommended minimum:

| Variable | Value | Required |
|---|---|---|
| STRUCTURARAG_ACCESS_PASSWORD | A long unique password | Strongly recommended before public use |
| STRUCTURARAG_ACCESS_USERNAME | structurarag or your own username | Optional |
| STRUCTURARAG_ALLOWED_HOSTS | Comma-separated additional domains, if any | Only for extra aliases not exposed by Vercel system variables |
| STRUCTURARAG_VERCEL_DIRECT_UPLOAD_BYTES | 4194304 | Direct Function fallback; hard-capped at 4 MiB |
| STRUCTURARAG_VERCEL_BLOB_MAX_UPLOAD_BYTES | 104857600 | Private Blob application cap; hard-capped at 100 MiB |
| STRUCTURARAG_VERCEL_CONVERT_TIMEOUT | 240 | Default is 240 seconds; Function code permits at most 270 seconds |
| STRUCTURARAG_PAGES_PER_CALL | 1 | Default is 1 |
| BLOB_STORE_ID | Added when a Blob store is connected | Required for Python Blob access through OIDC |
| VERCEL_OIDC_TOKEN | Provided by Vercel | Required with BLOB_STORE_ID for Python Blob access |
| BLOB_READ_WRITE_TOKEN | Enable “Add a read-write token env var” on the Private Blob store connection | Required for browser client-token generation |

Small PDFs can use the synchronous Function request path (4 MiB fallback). When a Private Vercel Blob store is connected, Vercel OIDC is available to the Python Function, BLOB_READ_WRITE_TOKEN is enabled for client uploads, and STRUCTURARAG_ACCESS_PASSWORD is set, the UI activates a direct browser-to-Blob upload path capped at 100 MiB per PDF. The Function streams the private input Blob to temporary storage, converts it synchronously, writes the DOCX or RAG Bundle to a private output Blob, and returns a short-lived signed download URL. The source Blob is deleted after successful conversion; output Blobs remain in the store and should be removed when no longer needed.

**Access control:** `STRUCTURARAG_ACCESS_PASSWORD` is optional. When it is set, the app enforces HTTP Basic Authentication on the page and API routes. When omitted, app-level Basic Authentication is disabled and the production URL is publicly reachable unless a separate Vercel access-control policy protects it. Anyone who can reach the endpoint may submit PDFs; avoid uploading confidential documents to an unprotected public deployment. Keep passwords in Vercel Environment Variables, never in source code.

The host guard automatically permits Vercel's `VERCEL_URL`, `VERCEL_BRANCH_URL`, and `VERCEL_PROJECT_PRODUCTION_URL` system domains. Add only any additional custom alias to `STRUCTURARAG_ALLOWED_HOSTS`; these system variables are populated when **Automatically expose System Environment Variables** is enabled for the project.

## 3. Verify the deployment

After deployment, open:

- https://YOUR-PROJECT.vercel.app/
- https://YOUR-PROJECT.vercel.app/api/health

The health endpoint should report:

- runtime: "vercel"
- providers.heuristic.available: true
- providers.local.configured: false until an endpoint is configured
- providers.cloud_oauth.available: false until the hosted OAuth use case is approved and implemented

Select **Rule-Based · Offline**, upload a small text-based PDF, and keep the default **DOCX utama** output or choose **RAG Bundle** to download the DOCX plus DSL TXT, chunks JSONL, and manifest in one ZIP.

## 4. Enable AI Lokal on Vercel

Vercel cannot reach http://127.0.0.1:11434 on your personal laptop. A hosted Function runs remotely. For AI Lokal on Vercel, run Ollama or another OpenAI-compatible model server on a machine/VPS that is securely reachable over HTTPS.

Example Ollama setup on the model host:

~~~bash
ollama pull qwen2.5:7b-instruct
ollama serve
~~~

Expose the model only through an authenticated HTTPS gateway or private tunnel. Do not publish an unauthenticated Ollama port to the public internet.

Then add these Vercel environment variables:

| Variable | Example |
|---|---|
| STRUCTURARAG_LOCAL_AI_BASE_URL | https://YOUR-SECURE-MODEL-HOST/v1 |
| STRUCTURARAG_LOCAL_AI_MODEL | qwen2.5:7b-instruct |
| STRUCTURARAG_LOCAL_AI_API_KEY | Gateway bearer token (if required) |

The local provider sends requests to /chat/completions using the OpenAI-compatible protocol. The API key stays in the server environment and is not sent to browser JavaScript. After adding environment variables, redeploy and select **AI Lokal**.

For a local desktop deployment, the default endpoint is http://127.0.0.1:11434/v1; configure Ollama on the same machine as the StructuraRAG server.

## 5. Cloud AI and ChatGPT OAuth

The intended Cloud AI option is **Sign in with ChatGPT**, not a browser-stored API key.

There is an important platform/permission distinction:

- ChatGPT OAuth identity sign-in does not, by itself, grant access to a user's ChatGPT plan for model inference.
- OpenAI documents ChatGPT plan usage for eligible open-source clients, but states that paid or remotely hosted applications should complete its interest/approval process.
- StructuraRAG on Vercel is a remotely hosted service. Do not copy a local Codex CLI token, refresh token, or undocumented credential file into Vercel.
- Therefore the Cloud OAuth option is shown as pending and intentionally disabled on this deployment until the remote-hosted use case is approved.

Before enabling it:

1. Review the official [Sign in with ChatGPT overview](https://developers.openai.com/siwc/token-sharing-open-source).
2. Contact OpenAI through the approval/interest process described for remote-hosted usage.
3. Obtain confirmation of the supported hosted OAuth flow, allowed scopes, client registration, callback URLs, and usage terms.
4. Implement Authorization Code + PKCE, state/nonce validation, ID-token validation, token refresh, revocation, and per-user session handling according to the approved flow.
5. Store OAuth credentials encrypted in a persistent database with strict per-user access controls. Never store them in browser local storage, source control, logs, or a shared unencrypted JSON file.
6. Enable the Cloud OAuth selector only after the full flow and inference entitlement have been tested.

Until these steps are completed, use Rule-Based or AI Lokal on Vercel. This is deliberate: the app must not present ordinary OAuth sign-in as proof that ChatGPT plan inference is authorized.

## 6. Vercel limits and the large-file path

Deployment size is a separate platform limit, not the PDF upload limit or the Function response limit. Vercel's current limits list a 100 MB static-file upload limit on Hobby and 1 GB on Pro. This is enforced by Vercel and cannot be changed with vercel.json. Function bundle limits are separate. includeFiles and excludeFiles select files for the Function bundle; they do not define a custom deployment-size cap. StructuraRAG therefore does not add a fictional maxBundleSize: 100 MB setting.

- The legacy Function upload and direct Function response path remain capped at 4 MiB.
- The separate Private Blob browser-upload path has a StructuraRAG cap of 100 MiB per PDF. The browser sends the bytes directly to Blob, not through the Function request body.
- The output DOCX or ZIP is stored in Private Blob and downloaded using a five-minute signed URL. This avoids returning a large response body from the Function.
- Conversion remains synchronous. The 100 MiB upload cap does not guarantee every document can finish within the Function duration or memory budget. Large page counts, OCR-heavy files, and batch processing still need an external worker.
- A Private Blob store is additional object storage, not an increase to the Vercel Function bundle or memory limit.

The direct upload feature is enabled only when the Private Blob store is connected, BLOB_READ_WRITE_TOKEN is available for browser client-token generation, and STRUCTURARAG_ACCESS_PASSWORD is configured. The Python Function can use Vercel OIDC through BLOB_STORE_ID and VERCEL_OIDC_TOKEN. A missing read-write token should leave the UI on the 4 MiB fallback rather than advertising an upload path that cannot generate client tokens.

For scanned PDFs, lengthy OCR, or batch processing, use a durable worker architecture with private object storage, a persistent queue, and a worker service. Do not rely on in-process threads, SQLite, or temporary Function storage for durable Vercel jobs.

## 7. Local development and deployment commands

Install dependencies:

~~~bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
source .venv/bin/activate

python -m pip install -r requirements.txt
~~~

Run the local app:

~~~bash
python -m uvicorn webapp.app:app --host 127.0.0.1 --port 8000
~~~

Optional Vercel CLI deployment:

~~~bash
npm install -g vercel
vercel login
vercel
~~~

After checking the preview deployment, deploy production:

~~~bash
vercel --prod
~~~

You can also connect the GitHub repository in Vercel for automatic preview deployments and production deploys from the configured branch.

## Troubleshooting

| Symptom | Likely reason | Action |
|---|---|---|
| 404 or import error | Vercel root directory is wrong | Set Root Directory to repository root |
| Missing pymupdf or docx | Root requirements.txt not used | Redeploy and inspect build logs |
| 413 on upload | Direct Function path exceeds 4 MiB or Private Blob path exceeds the 100 MiB app cap | Use a smaller PDF or an external worker for larger documents |
| Large Blob feature unavailable | Private Blob store, BLOB_READ_WRITE_TOKEN, or STRUCTURARAG_ACCESS_PASSWORD is missing | Connect a Private Blob store and enable its read-write token environment variable |
| Signed output download fails | Private Blob OIDC/token configuration is missing or unavailable | Check BLOB_STORE_ID, VERCEL_OIDC_TOKEN, and Function logs |
| 504 on conversion | Runtime exceeds configured timeout | Use a smaller PDF or external worker |
| AI Lokal unavailable | URL not set, not HTTPS, or unreachable | Configure a secure reachable model endpoint |
| ChatGPT OAuth unavailable | Hosted inference entitlement not approved/implemented | Follow the Cloud OAuth approval steps above |
| Missing static page/logo | Bundled paths are incomplete | Keep webapp/static/** included in vercel.json |

## Security checklist

- [ ] Set STRUCTURARAG_ACCESS_PASSWORD or enable Vercel Deployment Protection.
- [ ] Use HTTPS for external model endpoints.
- [ ] Keep model keys and OAuth secrets in Vercel Environment Variables.
- [ ] Use a Private Blob store for input and output documents.
- [ ] Enable the Blob read-write token only for the project environments that need browser uploads; never expose it in browser code or commit it.
- [ ] Review output Blob retention and delete generated files when no longer needed.
- [ ] Review model-host access logs and data-retention policy.
- [ ] Do not enable ChatGPT plan OAuth before written approval for remote-hosted use.
