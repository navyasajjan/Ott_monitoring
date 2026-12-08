import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: `npm run dev` with the API on :8080. Build: the API serves dist/ itself.
export default defineConfig({
  plugins: [react()],
  // changeOrigin false: keep the browser's Host so the API's same-site check (security.csrf_ok) matches Origin.
  server: {
    proxy: {
      "/api": { target: "http://127.0.0.1:8080", changeOrigin: false },
      "/evidence": { target: "http://127.0.0.1:8080", changeOrigin: false },
    },
  },
});
