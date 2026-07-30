import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server proxies /process and /stats to the FastAPI backend so the
// dashboard can be run with `npm run dev` alongside
// `uvicorn hybrid_llm_processor.api.main:app` without a CORS round trip.
//
// Backend target is overridable via VITE_BACKEND_URL because "the backend"
// means a different address depending on how this is run: 127.0.0.1:8000
// for local `npm run dev` next to a locally-running uvicorn (the default,
// unchanged), or the Compose service name `http://backend:8000` when this
// runs inside its own container talking to a sibling container (see
// docker-compose.yml) -- containers can't reach each other via 127.0.0.1.
const backendUrl = process.env.VITE_BACKEND_URL || "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    host: true, // bind 0.0.0.0 so the dev server is reachable from outside its container
    proxy: {
      "/process": backendUrl,
      "/stats": backendUrl,
      "/health": backendUrl,
    },
  },
});
