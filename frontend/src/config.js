const isViteLocal =
  typeof window !== "undefined" &&
  (window.location.port === "5173" || window.location.port === "4173");

export const API_URL =
  import.meta.env.VITE_API_URL ?? (isViteLocal ? "http://127.0.0.1:8000" : "");

export const STREAM_URL =
  import.meta.env.VITE_STREAM_URL ?? (isViteLocal ? "http://127.0.0.1:8001" : "/stream");
