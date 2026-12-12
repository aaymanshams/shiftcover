import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

// In development the API is proxied, so the browser talks to one origin.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "VITE_");
  return {
    plugins: [react()],
    server: {
      proxy: {
        "/api": env.VITE_API_PROXY ?? "http://localhost:8000",
      },
    },
  };
});
