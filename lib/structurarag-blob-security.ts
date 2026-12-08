import { timingSafeEqual } from "node:crypto";

function equalSecret(actual: string, expected: string): boolean {
  const a = Buffer.from(actual, "utf8");
  const b = Buffer.from(expected, "utf8");
  return a.length === b.length && timingSafeEqual(a, b);
}

function privateBlobConfigured(): boolean {
  const hasStaticToken = Boolean(process.env.BLOB_READ_WRITE_TOKEN);
  const hasOidc = Boolean(
    process.env.BLOB_STORE_ID && process.env.VERCEL_OIDC_TOKEN,
  );
  return hasStaticToken || hasOidc;
}

function privateBlobClientUploadConfigured(): boolean {
  // handleUpload generates browser client tokens using the static read-write token.
  return Boolean(process.env.BLOB_READ_WRITE_TOKEN);
}

function allowedHosts(): Set<string> {
  const values = [
    process.env.VERCEL_URL || "",
    process.env.VERCEL_BRANCH_URL || "",
    process.env.VERCEL_PROJECT_PRODUCTION_URL || "",
    ...(process.env.STRUCTURARAG_ALLOWED_HOSTS || "").split(","),
  ];
  const hosts = new Set<string>();

  for (const value of values) {
    const item = value.trim();
    if (!item) continue;
    try {
      const parsed = new URL(item.includes("://") ? item : "https://" + item);
      hosts.add(parsed.hostname.toLowerCase());
    } catch {
      // Invalid optional host entries are ignored.
    }
  }
  return hosts;
}

export function requireBlobAccess(request: Request): Response | null {
  if (process.env.VERCEL !== "1") {
    return Response.json(
      { detail: "Endpoint ini hanya tersedia pada deployment Vercel." },
      { status: 404 },
    );
  }
  if (!privateBlobConfigured()) {
    return Response.json(
      { detail: "Private Vercel Blob belum terhubung ke project ini." },
      { status: 503 },
    );
  }

  const expectedPassword = process.env.STRUCTURARAG_ACCESS_PASSWORD || "";
  if (!expectedPassword) {
    return Response.json(
      { detail: "Atur STRUCTURARAG_ACCESS_PASSWORD sebelum memakai upload Blob." },
      { status: 503 },
    );
  }

  const url = new URL(request.url);
  const hostHeader = request.headers.get("host") || url.host;
  const host = hostHeader.split(":")[0].toLowerCase();
  const hosts = allowedHosts();
  if (!hosts.has(host)) {
    return Response.json({ detail: "Host tidak diizinkan." }, { status: 403 });
  }

  const origin = request.headers.get("origin");
  if (origin) {
    try {
      if (new URL(origin).host.toLowerCase() !== hostHeader.toLowerCase()) {
        return Response.json({ detail: "Origin tidak diizinkan." }, { status: 403 });
      }
    } catch {
      return Response.json({ detail: "Origin tidak valid." }, { status: 403 });
    }
  }

  const authorization = request.headers.get("authorization") || "";
  const [scheme, encoded = ""] = authorization.split(" ", 2);
  if (scheme.toLowerCase() !== "basic" || !encoded) {
    return new Response("Authentication required.", {
      status: 401,
      headers: { "WWW-Authenticate": 'Basic realm="StructuraRAG", charset="UTF-8"' },
    });
  }

  let decoded = "";
  try {
    decoded = Buffer.from(encoded, "base64").toString("utf8");
  } catch {
    decoded = "";
  }

  const separator = decoded.indexOf(":");
  if (separator < 0) {
    return new Response("Authentication required.", { status: 401 });
  }

  const username = decoded.slice(0, separator);
  const password = decoded.slice(separator + 1);
  const expectedUsername = process.env.STRUCTURARAG_ACCESS_USERNAME || "structurarag";

  if (
    !equalSecret(username, expectedUsername) ||
    !equalSecret(password, expectedPassword)
  ) {
    return new Response("Authentication required.", {
      status: 401,
      headers: { "WWW-Authenticate": 'Basic realm="StructuraRAG", charset="UTF-8"' },
    });
  }
  return null;
}

export { privateBlobClientUploadConfigured, privateBlobConfigured };
