import { issueSignedToken, presignUrl } from "@vercel/blob";
import { privateBlobConfigured, requireBlobAccess } from "../lib/structurarag-blob-security";

const OUTPUT_PREFIX = "structurarag-output/";
const SIGNED_URL_TTL_MS = 5 * 60 * 1000;

export default async function handler(request: Request): Promise<Response> {
  if (request.method !== "POST") {
    return Response.json({ detail: "Method not allowed." }, { status: 405 });
  }
  if (!privateBlobConfigured()) {
    return Response.json({ detail: "Private Vercel Blob belum terhubung." }, { status: 503 });
  }

  const authError = requireBlobAccess(request);
  if (authError) return authError;

  let pathname = "";
  try {
    const body = (await request.json()) as { pathname?: unknown };
    pathname = typeof body.pathname === "string" ? body.pathname : "";
  } catch {
    return Response.json({ detail: "Invalid request body." }, { status: 400 });
  }

  if (
    !pathname.startsWith(OUTPUT_PREFIX) ||
    pathname.includes("..") ||
    pathname.includes("\\") ||
    pathname.includes("?") ||
    pathname.includes("#")
  ) {
    return Response.json({ detail: "Output Blob pathname is invalid." }, { status: 400 });
  }

  const validUntil = Date.now() + SIGNED_URL_TTL_MS;
  try {
    const token = await issueSignedToken({
      pathname,
      operations: ["get"],
      validUntil,
    });
    const { presignedUrl } = await presignUrl(token, {
      pathname,
      operation: "get",
      access: "private",
      validUntil,
    });
    return Response.json({
      url: presignedUrl,
      expires_in_seconds: SIGNED_URL_TTL_MS / 1000,
    });
  } catch (error) {
    const detail =
      error instanceof Error ? error.message : "Could not create download URL.";
    return Response.json({ detail }, { status: 500 });
  }
}
