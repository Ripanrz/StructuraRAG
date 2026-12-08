import { handleUpload, type HandleUploadBody } from "@vercel/blob/client";
import { privateBlobConfigured, requireBlobAccess } from "../lib/structurarag-blob-security";

const MAX_PDF_BYTES = 100 * 1024 * 1024;
const INPUT_PREFIX = "structurarag-input/";

export default async function handler(request: Request): Promise<Response> {
  if (request.method !== "POST") {
    return Response.json({ detail: "Method not allowed." }, { status: 405 });
  }
  if (!privateBlobConfigured(request)) {
    return Response.json({ detail: "Private Vercel Blob belum terhubung." }, { status: 503 });
  }

  const initialAuthError = requireBlobAccess(request);
  if (initialAuthError) return initialAuthError;

  let body: HandleUploadBody;
  try {
    body = (await request.json()) as HandleUploadBody;
  } catch {
    return Response.json({ detail: "Invalid upload request body." }, { status: 400 });
  }

  try {
    const response = await handleUpload({
      body,
      request,
      onBeforeGenerateToken: async (pathname) => {
        const authError = requireBlobAccess(request);
        if (authError) {
          throw new Error("Authentication is required to upload a PDF.");
        }
        if (
          !pathname.startsWith(INPUT_PREFIX) ||
          !pathname.toLowerCase().endsWith(".pdf") ||
          pathname.includes("..") ||
          pathname.includes("\\") ||
          pathname.includes("?") ||
          pathname.includes("#")
        ) {
          throw new Error("Only PDF files under the StructuraRAG input prefix are allowed.");
        }
        return {
          allowedContentTypes: ["application/pdf", "application/octet-stream"],
          maximumSizeInBytes: MAX_PDF_BYTES,
          addRandomSuffix: true,
          validUntil: Date.now() + 30 * 60 * 1000,
        };
      },
      onUploadCompleted: async ({ blob }) => {
        if (
          !blob.pathname.startsWith(INPUT_PREFIX) ||
          !blob.pathname.toLowerCase().endsWith(".pdf")
        ) {
          throw new Error("Unexpected Blob pathname after upload.");
        }
      },
    });
    return Response.json(response);
  } catch (error) {
    const detail =
      error instanceof Error ? error.message : "Blob upload token generation failed.";
    return Response.json({ detail }, { status: 400 });
  }
}
