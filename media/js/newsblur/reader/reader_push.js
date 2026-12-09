// reader_push.js: turn desktop notifications on and off for this browser.
//
// Subscribing is three steps that all have to succeed: ask the browser for
// permission, register the service worker, then hand the subscription to the
// server. Each failure is reported in the reader's own toast so the user knows
// which step stopped.

NEWSBLUR.push = {

    supported: function () {
        return 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
    },

    registration: function () {
        if (this._registration) return Promise.resolve(this._registration);
        var self = this;
        var urls = NEWSBLUR.URLs || {};
        var worker_url = urls['pwa-service-worker'] || '/service-worker.js';

        return navigator.serviceWorker.getRegistration().then(function (registration) {
            if (registration) return registration;
            // pwa.js registers on load, but only outside DEBUG. Subscribing has to
            // work either way, so this is the second registration path.
            return navigator.serviceWorker.register(worker_url, { scope: '/' });
        }).then(function (registration) {
            // subscribe() refuses while the worker is still installing, so wait for
            // the browser to report an active one rather than racing it.
            return navigator.serviceWorker.ready.then(function (ready) {
                self._registration = ready || registration;
                return self._registration;
            });
        });
    },

    enable: function () {
        var self = this;

        if (!this.supported()) {
            NEWSBLUR.utils.show_message(gettext('This browser cannot show notifications.'));
            return;
        }

        this.registration().then(function (registration) {
            return Notification.requestPermission().then(function (permission) {
                if (permission !== 'granted') {
                    throw new Error(gettext('Notifications were blocked for this site.'));
                }
                return $.getJSON(NEWSBLUR.URLs['push-key']);
            }).then(function (response) {
                if (!response || !response.enabled || !response.public_key) {
                    throw new Error(gettext('Notifications are not configured on this server.'));
                }
                return self.subscribe(registration, response.public_key);
            });
        }).catch(function (error) {
            NEWSBLUR.utils.show_message(error.message || gettext('Could not enable notifications.'));
        });
    },

    subscribe: function (registration, publicKey) {
        var self = this;
        return registration.pushManager.getSubscription().then(function (existing) {
            if (existing) return existing;
            return registration.pushManager.subscribe({
                userVisibleOnly: true,
                applicationServerKey: self.decode_key(publicKey)
            });
        }).then(function (subscription) {
            return $.ajax({
                url: NEWSBLUR.URLs['push-subscribe'],
                type: 'POST',
                contentType: 'application/json',
                data: JSON.stringify(subscription.toJSON())
            }).then(function () {
                NEWSBLUR.utils.show_message(gettext('Notifications are on for this browser.'));
                return subscription;
            });
        });
    },

    disable: function () {
        var self = this;
        this.registration().then(function (registration) {
            return registration.pushManager.getSubscription();
        }).then(function (subscription) {
            if (!subscription) {
                NEWSBLUR.utils.show_message(gettext('Notifications are already off for this browser.'));
                return;
            }
            var endpoint = subscription.endpoint;
            return subscription.unsubscribe().then(function () {
                return $.ajax({
                    url: NEWSBLUR.URLs['push-unsubscribe'],
                    type: 'POST',
                    contentType: 'application/json',
                    data: JSON.stringify({ endpoint: endpoint })
                });
            }).then(function () {
                NEWSBLUR.utils.show_message(gettext('Notifications are off for this browser.'));
            });
        }).catch(function () {
            NEWSBLUR.utils.show_message(gettext('Could not turn notifications off.'));
        });
    },

    test: function () {
        $.ajax({
            url: NEWSBLUR.URLs['push-test'],
            type: 'POST',
            contentType: 'application/json',
            data: '{}'
        }).then(function (response) {
            var message = response && response.sent
                ? gettext('Test notification sent.')
                : gettext('No browser is subscribed yet.');
            NEWSBLUR.utils.show_message(message);
        }).catch(function () {
            NEWSBLUR.utils.show_message(gettext('Could not send a test notification.'));
        });
    },

    // applicationServerKey wants bytes, not the base64url string the server sends.
    decode_key: function (base64) {
        var padding = '='.repeat((4 - base64.length % 4) % 4);
        var normalised = (base64 + padding).replace(/-/g, '+').replace(/_/g, '/');
        var raw = window.atob(normalised);
        var bytes = new Uint8Array(raw.length);
        for (var i = 0; i < raw.length; i++) {
            bytes[i] = raw.charCodeAt(i);
        }
        return bytes;
    }
};
