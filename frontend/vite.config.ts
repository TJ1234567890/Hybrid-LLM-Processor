import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server proxies /process and /stats to the FastAPI backend (default
// port 8000) so the dashboard can be run with `npm run dev` alongside
// `uvicorn hybrid_llm_processor.api.main:app` without a CORS round trip.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/process": "http://127.0.0.1:8000",
      "/stats": "http://127.0.0.1:8000",
      "/health": "http://127.0.0.1:8000",
    },
  },
});
