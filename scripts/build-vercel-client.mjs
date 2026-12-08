import { build } from "esbuild";

await build({
  entryPoints: ["webapp/static/blob-upload-client.ts"],
  outfile: "webapp/static/blob-upload-client.js",
  bundle: true,
  platform: "browser",
  format: "iife",
  globalName: "StructuraRAGBlobUploadBundle",
  target: ["es2022"],
  minify: true,
  sourcemap: false,
});
console.log("Built browser-side Vercel Blob upload helper.");
