import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: `npm run dev` with the API on :8080. Build: the API serves dist/ itself.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:8080", "/evidence": "http://127.0.0.1:8080" } },
});
