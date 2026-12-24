import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  base: "./",
  // The build is committed inside the Python package, so using the tool does not need Node.
  build: { outDir: "../src/flight_recorder/web", emptyOutDir: true },
  server: {
    proxy: { "/api": { target: "http://localhost:4747", headers: { origin: "http://localhost:4747" } } },
  },
});
