/** The service worker that makes the web app installable on a phone (ADR 0083). It caches
 * nothing; it is only registered where a browser allows one: HTTPS, or this computer. */
export function registerInstall(
  nav: Pick<Navigator, "serviceWorker"> | undefined = globalThis.navigator,
  secure: boolean = globalThis.isSecureContext === true,
): Promise<boolean> {
  if (!secure || !nav || !("serviceWorker" in nav) || !nav.serviceWorker) {
    return Promise.resolve(false);
  }
  return nav.serviceWorker.register("/sw.js", { scope: "/" }).then(
    () => true,
    () => false, // installing is a nicety: the app works the same without it
  );
}
