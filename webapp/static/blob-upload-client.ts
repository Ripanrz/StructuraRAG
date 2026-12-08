import { upload } from "@vercel/blob/client";

type ProgressCallback = (loaded: number, total: number, percentage: number) => void;

declare global {
  interface Window {
    StructuraRAGBlobUpload?: {
      uploadPdf: (
        file: File,
        onProgress?: ProgressCallback,
      ) => Promise<{ pathname: string; size: number; contentType: string }>;
    };
  }
}

async function uploadPdf(file: File, onProgress?: ProgressCallback) {
  const safeName =
    file.name.replace(/[^A-Za-z0-9._-]/g, "_").slice(-120) || "source.pdf";
  const pathname =
    "structurarag-input/" + crypto.randomUUID() + "/" + safeName;

  const result = await upload(pathname, file, {
    access: "private",
    contentType: "application/pdf",
    handleUploadUrl: "/api/structurarag-blob-upload",
    multipart: file.size >= 50 * 1024 * 1024,
    onUploadProgress: (event) => {
      onProgress?.(event.loaded, event.total, event.percentage);
    },
  });

  return {
    pathname: result.pathname,
    size: file.size,
    contentType: result.contentType || "application/pdf",
  };
}

window.StructuraRAGBlobUpload = { uploadPdf };
