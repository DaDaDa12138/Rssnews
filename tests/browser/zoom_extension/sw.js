// R56 P1-C test helper: apply a real browser zoom (chrome.tabs.setZoom,
// the same HostZoomMap mechanism as Ctrl+'+') to the reader hosts.
//
// This is not a CSS transform or a viewport resize: the browser layout
// viewport shrinks to width / zoom while the window stays 1440x900.
const ZOOM = 2;
const HOSTS = ['127.0.0.1', 'localhost', 'newsblur.uhi.site'];

function shouldZoom(url) {
    try {
        const parsed = new URL(url);
        return HOSTS.indexOf(parsed.hostname) !== -1;
    } catch (error) {
        return false;
    }
}

chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
    if (changeInfo.status !== 'complete' || !tab || !tab.url) return;
    if (!shouldZoom(tab.url)) return;
    chrome.tabs.setZoom(tabId, ZOOM, () => {
        if (chrome.runtime.lastError) {
            console.warn('R56 zoom failed: ' + chrome.runtime.lastError.message);
        }
    });
});
