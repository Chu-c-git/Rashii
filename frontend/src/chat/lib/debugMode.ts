/** 網址帶 ?debug（任何值、任何路徑）就進除錯版 */
export function isDebugMode(): boolean {
  return new URLSearchParams(window.location.search).has("debug");
}
