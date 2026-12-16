// Enzo's service worker (ADR 0083): it makes the web app installable on a phone, and nothing more.
// It caches nothing and handles no request, so no chat, file or answer is ever kept by it.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));
