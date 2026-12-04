import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

/**
 * React and its scheduler — one vendor chunk: it changes only with a dependency update, so a release of the app code
 * leaves it in the webview cache (Caddy: /assets/* immutable). Screens are lazy chunks (src/screens/lazy.ts).
 */
function vendorChunk(id: string): string | undefined {
  if (/[\\/]node_modules[\\/](react|react-dom|scheduler)[\\/]/.test(id)) return "vendor-react";
  return undefined;
}

// Mini App build. Env (build time): VITE_BFF_URL, VITE_BOT_USERNAME, VITE_DEV_INIT_DATA (dev only).
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, strictPort: true, host: true },
  preview: { port: 4173, strictPort: true },
  build: {
    target: "es2022",
    sourcemap: false,
    assetsInlineLimit: 0,
    cssCodeSplit: false,
    reportCompressedSize: false,
    rollupOptions: { output: { manualChunks: vendorChunk } },
  },
});
