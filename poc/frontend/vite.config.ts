import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: `npm run dev` on http://localhost:3000 with the API (poc/backend) on :5000. Build: `npm run build` writes dist/.
export default defineConfig({
  plugins: [react()],
  // changeOrigin false: keep the browser's Host so the API's same-site check (security.csrf_ok) matches Origin.
  server: {
    port: 3000,
    strictPort: true, // fail instead of moving to another port, so the address is always :3000
    proxy: {
      "/api": { target: "http://127.0.0.1:5000", changeOrigin: false },
      "/evidence": { target: "http://127.0.0.1:5000", changeOrigin: false },
    },
  },
});
