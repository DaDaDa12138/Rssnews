// reader_network_route.js: per-feed "source network access" settings in the feed
// options popover. Staff choose between Direct and a trusted HTTP CONNECT route
// profile; ordinary subscribers only see the feed's effective status. The server
// is authoritative: this file never decides a route or accepts an arbitrary URL
// for the connectivity test (the test endpoint uses the feed's own address).

(function () {
    if (!NEWSBLUR.FeedOptionsPopover) return;
    var proto = NEWSBLUR.FeedOptionsPopover.prototype;
    if (proto._network_route_ready) return;
    proto._network_route_ready = true;

    var original_render = proto.render;
    proto.render = function () {
        var result = original_render.apply(this, arguments);
        this.render_network_route_section();
        return result;
    };

    var original_close = proto.close;
    proto.close = function () {
        this._network_route_request_id = (this._network_route_request_id || 0) + 1;
        return original_close.apply(this, arguments);
    };

    proto.render_network_route_section = function () {
        var feed_id = parseInt(this.options.feed_id, 10);
        if (!feed_id || String(feed_id) !== String(this.options.feed_id)) return;
        if (!NEWSBLUR.URLs || !NEWSBLUR.URLs['feed-network-route']) return;
        if (!NEWSBLUR.assets.get_feed(feed_id)) return;

        var $section = $.make('div', { className: 'NB-popover-section NB-feed-network-route' }, [
            $.make('div', { className: 'NB-feed-network-route-title' }, gettext('Source network access')),
            $.make('div', { className: 'NB-feed-network-route-status' }, gettext('Loading…')),
            $.make('div', { className: 'NB-feed-network-route-feedback' })
        ]);
        this.$el.append($section);
        this.load_network_route(feed_id);
    };

    proto.load_network_route = function (feed_id) {
        var self = this;
        var request_id = (this._network_route_request_id || 0) + 1;
        this._network_route_request_id = request_id;
        this.$('.NB-feed-network-route-feedback').text('').removeClass('NB-error NB-saved');
        NEWSBLUR.assets.make_request(NEWSBLUR.URLs['feed-network-route'], {
            feed_id: feed_id
        }, function (data) {
            if (request_id !== self._network_route_request_id) return;
            self._network_route_data = data;
            self.draw_network_route(feed_id, data);
        }, function (data) {
            if (request_id !== self._network_route_request_id) return;
            self.$('.NB-feed-network-route-status').text(
                (data && data.message) || gettext('Could not load network access settings.')
            );
        }, {
            request_type: 'GET',
            ajax_group: 'statistics',
            retry: false
        });
    };

    proto.draw_network_route = function (feed_id, data) {
        var self = this;
        var $section = this.$('.NB-feed-network-route');
        if (!$section.length) return;
        var route = data.network_route || {};
        var $status = $section.find('.NB-feed-network-route-status').empty();
        $section.find('.NB-feed-network-route-actions').remove();
        $section.find('.NB-feed-health-link-section').remove();

        var health_feed = NEWSBLUR.assets.get_feed(feed_id);
        var $health = $.make('div', { className: 'NB-popover-section NB-feed-health-link-section' }, [
            $.make('button', {
                type: 'button',
                className: 'NB-button NB-feed-health-open-link',
                title: gettext('Open feed health and diagnostics')
            }, gettext('Feed health & diagnostics'))
        ]);
        $health.find('.NB-feed-health-open-link').on('click', function () {
            self.close();
            NEWSBLUR.reader.open_feed_health({ query: health_feed ? (health_feed.get('feed_title') || '') : '' });
        });
        $section.append($health);

        if (!data.is_staff) {
            // Ordinary subscribers can see which route their feed uses, but the
            // shared routing itself is managed by staff.
            var status_text;
            if (route.mode === 'direct') {
                status_text = gettext('Direct: the server fetches this feed and its images directly.');
            } else if (route.mode === 'proxy') {
                status_text = route.profile_name ?
                    interpolate(gettext('Via trusted route “%(name)s”.'), { name: route.profile_name }, true) :
                    gettext('Via a trusted route.');
            } else {
                status_text = gettext('Unavailable: source network access is not working for this feed.');
            }
            $status.text(status_text);
            return;
        }

        var profiles = data.profiles || [];
        var $select = $.make('select', {
            id: 'NB-feed-network-route-select',
            className: 'NB-feed-network-route-select'
        }, [
            $.make('option', { value: 'direct' }, gettext('Direct (no proxy)'))
        ]);
        _.each(profiles, function (profile) {
            var label = profile.name;
            if (!profile.enabled) label += ' — ' + gettext('disabled');
            else if (!profile.available) label += ' — ' + gettext('unavailable');
            $select.append($.make('option', { value: 'profile:' + profile.id }, label));
        });
        var selected = (route.mode === 'proxy' && route.profile_id) ?
            'profile:' + route.profile_id : 'direct';
        $select.val(selected);
        $status.append($.make('label', {
            'for': 'NB-feed-network-route-select',
            className: 'NB-feed-network-route-label'
        }, gettext('Fetch this feed and its images via')));
        $status.append($select);
        if (route.mode === 'unavailable') {
            $status.append($.make('div', { className: 'NB-feed-network-route-warning' },
                gettext('This feed is unavailable: ') + (route.reason || gettext('unknown'))));
        }

        var $save = $.make('button', {
            type: 'button',
            className: 'NB-feed-network-route-save'
        }, gettext('Save'));
        var $test = $.make('button', {
            type: 'button',
            className: 'NB-feed-network-route-test'
        }, gettext('Test route'));
        $section.append($.make('div', { className: 'NB-feed-network-route-actions' }, [$save, $test]));
        $save.on('click', function () {
            self.save_network_route(feed_id);
        });
        $test.on('click', function () {
            self.test_network_route(feed_id);
        });
    };

    proto.save_network_route = function (feed_id) {
        var self = this;
        var value = this.$('.NB-feed-network-route-select').val() || 'direct';
        var params = {
            feed_id: feed_id,
            mode: value === 'direct' ? 'direct' : 'profile'
        };
        if (value !== 'direct') params.profile_id = value.replace(/^profile:/, '');
        var $save = this.$('.NB-feed-network-route-save');
        var $feedback = this.$('.NB-feed-network-route-feedback');
        $save.prop('disabled', true);
        $feedback.text(gettext('Saving…')).removeClass('NB-error NB-saved');
        NEWSBLUR.assets.make_request(NEWSBLUR.URLs['save-feed-network-route'], params, function (data) {
            $save.prop('disabled', false);
            var feed = NEWSBLUR.assets.get_feed(feed_id);
            if (feed && data.network_route) feed.set('network_route', data.network_route);
            if (self._network_route_data) {
                self._network_route_data = _.extend({}, self._network_route_data, {
                    network_route: data.network_route,
                    profiles: data.profiles || self._network_route_data.profiles
                });
                self.draw_network_route(feed_id, self._network_route_data);
            }
            var $feedback_now = self.$('.NB-feed-network-route-feedback');
            var unavailable = data.network_route && data.network_route.mode === 'unavailable';
            $feedback_now.text(data.message || (unavailable ? gettext('Saved, but this route is unavailable.') : gettext('Saved')))
                .addClass(unavailable ? 'NB-error' : 'NB-saved')
                .removeClass(unavailable ? 'NB-saved' : 'NB-error');
        }, function (data) {
            $save.prop('disabled', false);
            $feedback.text((data && data.message) || gettext('Could not save'))
                .addClass('NB-error').removeClass('NB-saved');
        }, {
            retry: false
        });
    };

    proto.test_network_route = function (feed_id) {
        var self = this;
        var $test = this.$('.NB-feed-network-route-test');
        var $feedback = this.$('.NB-feed-network-route-feedback');
        $test.prop('disabled', true);
        $feedback.text(gettext('Testing route…')).removeClass('NB-error NB-saved');
        NEWSBLUR.assets.make_request(NEWSBLUR.URLs['test-feed-network-route'], {
            feed_id: feed_id
        }, function (data) {
            $test.prop('disabled', false);
            var $feedback_now = self.$('.NB-feed-network-route-feedback');
            if (data.ok) {
                $feedback_now.text(interpolate(gettext('Route works (HTTP %(status)s, %(ms)s ms).'), {
                    status: data.status || '',
                    ms: data.elapsed_ms || 0
                }, true)).addClass('NB-saved').removeClass('NB-error');
            } else {
                $feedback_now.text(interpolate(gettext('Route failed (%(reason)s).'), {
                    reason: data.error || data.reason || gettext('unavailable')
                }, true)).addClass('NB-error').removeClass('NB-saved');
            }
            if (data.network_route && self._network_route_data) {
                self._network_route_data.network_route = data.network_route;
                var feed = NEWSBLUR.assets.get_feed(feed_id);
                if (feed) feed.set('network_route', data.network_route);
            }
        }, function (data) {
            $test.prop('disabled', false);
            $feedback.text((data && data.message) || gettext('Could not test route'))
                .addClass('NB-error').removeClass('NB-saved');
        }, {
            retry: false
        });
    };
})();
