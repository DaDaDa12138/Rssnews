// R57 zoom helper: the test drives chrome.tabs.setZoom itself through
// worker.evaluate(). This service worker only keeps the extension alive and
// reports that it loaded; it never changes zoom automatically, so 100% and
// intermediate zoom levels can be measured without racing an onUpdated hook.
chrome.runtime.onInstalled.addListener(() => {});
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
    sendResponse({ ok: true, name: chrome.runtime.getManifest().name });
    return false;
});
