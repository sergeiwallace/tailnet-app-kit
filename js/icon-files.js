export const ICON_SOURCE = "app.svg";

export const ICON_FILES = Object.freeze([
  "apple-touch-icon.png",
  "favicon.ico",
  "favicon.svg",
  "maskable-icon-512x512.png",
  "pwa-192x192.png",
  "pwa-512x512.png",
  "pwa-64x64.png",
]);

export const MANIFEST_ICONS = Object.freeze([
  { src: "pwa-64x64.png", sizes: "64x64", type: "image/png" },
  { src: "pwa-192x192.png", sizes: "192x192", type: "image/png" },
  { src: "pwa-512x512.png", sizes: "512x512", type: "image/png" },
  { src: "maskable-icon-512x512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
]);
