import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  return {
    base: env.VITE_BASE ?? "/",
    plugins: [react()],
    server: {
      host: "127.0.0.1",
      port: 5173,
      // 后端换端口时不用改代码：ONEFOLD_API_PROXY=http://127.0.0.1:8010 npm run dev
      proxy: {
        "/api": process.env.ONEFOLD_API_PROXY || "http://127.0.0.1:8000",
        "/feed.xml": process.env.ONEFOLD_API_PROXY || "http://127.0.0.1:8000",
      },
    },
  };
});
