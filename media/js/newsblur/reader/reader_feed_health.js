// reader_feed_health.js: a feed health workbench for the reader's subscriptions.
//
// The server owns the judgement (errors, route, quiet time, and the last staff
// probe). This file only renders it: it never calls a feed "healthy" when the
// server said there is no observation yet, and it keeps the fresh route test
// separate from the already-stored probe result.

NEWSBLUR.ReaderFeedHealth = function (options) {
    var defaults = {
        'onOpen': function () {
            $(window).trigger('resize.simplemodal');
        },
        'width': 780
    };

    this.options = $.extend({}, defaults, options);
    this.model = NEWSBLUR.assets;
    this.state = { filter: 'all', query: this.options.query || '', sort: 'worst', page: 1, per_page: 25 };
    this.request_seq = 0;
    this.test_results = {};
    this.search_timer = null;
    this.runner();
};

NEWSBLUR.ReaderFeedHealth.prototype = new NEWSBLUR.Modal;
NEWSBLUR.ReaderFeedHealth.prototype.constructor = NEWSBLUR.ReaderFeedHealth;

_.extend(NEWSBLUR.ReaderFeedHealth.prototype, {

    runner: function () {
        this.make_modal();
        this.open_modal();
        this.fetch();
    },

    make_modal: function () {
        var self = this;

        this.$filters = $.make('div', { className: 'NB-feed-health-filters' });
        this.$search = $('<input type="search" class="NB-feed-health-search">')
            .attr('placeholder', gettext('Search subscriptions'))
            .attr('aria-label', gettext('Search subscriptions'))
            .val(this.state.query);
        this.$sort = $('<select class="NB-feed-health-sort" aria-label="' + gettext('Sort subscriptions') + '">')
            .append($('<option value="worst">').text(gettext('Worst first')))
            .append($('<option value="name">').text(gettext('Name')))
            .append($('<option value="recent">').text(gettext('Recently updated')))
            .append($('<option value="quietest">').text(gettext('Quietest first')));
        this.$list = $.make('div', { className: 'NB-feed-health-list' });
        this.$footer = $.make('div', { className: 'NB-feed-health-footer' });

        this.$body = $.make('div', { className: 'NB-feed-health-body' }, [
            $.make('div', { className: 'NB-feed-health-toolbar' }, [
                this.$search, this.$sort
            ]),
            this.$filters,
            this.$list,
            this.$footer
        ]);

        this.$modal = $.make('div', { className: 'NB-modal NB-modal-feed-health' }, [
            $.make('h2', { className: 'NB-modal-title' }, [
                $.make('div', { className: 'NB-icon' }),
                gettext('Feed health'),
                $.make('div', { className: 'NB-icon-dropdown' })
            ]),
            $.make('div', { className: 'NB-modal-subtitle' },
                gettext('Which subscriptions are failing, quiet, or not yet checked — and why.')),
            this.$body
        ]);

        this.$modal.on('click', '.NB-feed-health-filter', function (e) {
            e.preventDefault();
            var filter = $(this).attr('data-filter') || 'all';
            self.state.filter = filter;
            self.state.page = 1;
            self.fetch();
        });
        this.$modal.on('input', '.NB-feed-health-search', function () {
            clearTimeout(self.search_timer);
            self.search_timer = setTimeout(function () {
                self.state.query = $.trim($(this).val());
                self.state.page = 1;
                self.fetch();
            }.bind(this), 250);
        });
        this.$modal.on('change', '.NB-feed-health-sort', function () {
            self.state.sort = $(this).val() || 'worst';
            self.state.page = 1;
            self.fetch();
        });
        this.$modal.on('click', '.NB-feed-health-row-open', function (e) {
            e.preventDefault();
            var feed_id = parseInt($(this).attr('data-feed-id'), 10);
            if (!feed_id) return;
            $.modal.close();
            NEWSBLUR.reader.open_feed(feed_id);
        });
        this.$modal.on('click', '.NB-feed-health-test', function (e) {
            e.preventDefault();
            e.stopPropagation();
            self.test_route($(this).attr('data-feed-id'));
        });
        this.$modal.on('click', '.NB-feed-health-details-toggle', function (e) {
            e.preventDefault();
            e.stopPropagation();
            var $button = $(this);
            var $row = $button.closest('.NB-feed-health-row');
            var $panel = $row.find('.NB-feed-health-details').first();
            var open = $panel.toggleClass('NB-hidden').is(':visible');
            $button.attr('aria-expanded', open ? 'true' : 'false')
                .text(open ? gettext('Hide details') : gettext('Details'));
        });
        this.$modal.on('click', '.NB-feed-health-page', function (e) {
            e.preventDefault();
            var page = parseInt($(this).attr('data-page'), 10);
            if (!page || page < 1) return;
            self.state.page = page;
            self.fetch();
        });
    },

    fetch: function () {
        var self = this;
        var seq = ++this.request_seq;
        this.$list.empty().append($('<div class="NB-loading">'));
        $.ajax({
            url: NEWSBLUR.URLs['feed-health'],
            type: 'GET',
            dataType: 'json',
            data: {
                filter: this.state.filter,
                query: this.state.query,
                sort: this.state.sort,
                page: this.state.page,
                per_page: this.state.per_page
            },
            success: function (response) {
                if (seq !== self.request_seq) return;
                if (response && response.code === 1) {
                    self.render_rows(response);
                } else {
                    self.list_error(response && response.message);
                }
            },
            error: function () {
                if (seq !== self.request_seq) return;
                self.list_error('');
            }
        });
    },

    list_error: function (message) {
        this.$list.empty().append($('<div class="NB-feed-health-empty">')
            .text(message || gettext('Could not read feed health.')));
        this.$footer.empty();
    },

    status_label: function (status) {
        if (status === 'error') return gettext('Needs attention');
        if (status === 'quiet') return gettext('Quiet');
        if (status === 'unknown') return gettext('No data yet');
        return gettext('OK');
    },

    reason_label: function (code, row) {
        var probe = row.probe || {};
        var days = row.days_since_story;
        switch (code) {
            case 'fetch_errors':
                return interpolate(gettext('%(count)s failed fetches'), {
                    count: row.errors_since_good
                }, true);
            case 'feed_exception':
                return gettext('The source needs repair (address or feed exception)');
            case 'route_unavailable':
                return gettext('Saved network route is unavailable — fetching fails closed');
            case 'probe_failed':
                return gettext('Last test could not reach the feed');
            case 'probe_invalid':
                return interpolate(gettext('Last test returned something that is not a valid feed (%(reason)s)'), {
                    reason: probe.reason || gettext('invalid')
                }, true);
            case 'probe_incomplete':
                return interpolate(gettext('Last test got an incomplete feed (%(reason)s)'), {
                    reason: probe.reason || gettext('incomplete')
                }, true);
            case 'probe_valid_empty':
                return gettext('Last test: valid feed, no items');
            case 'no_observation':
                return gettext('Never fetched — there is not enough evidence to call this healthy');
            case 'no_story_on_record':
                return gettext('Fetched, but no story on record');
            case 'quiet_30d':
                return interpolate(gettext('Last story %(days)s days ago'), { days: days }, true);
            case 'quiet_60d':
                return gettext('More than 60 days without a story');
            case 'delivering':
                return gettext('Delivering normally');
            case 'via_proxy':
                return interpolate(gettext('Via proxy: %(name)s'), {
                    name: (row.route && row.route.profile_name) || gettext('saved route')
                }, true);
            case 'feed_empty':
                return gettext('The last test showed a valid feed with no current items');
            default:
                return '';
        }
    },

    probe_line: function (probe) {
        if (!probe || !probe.tested_at) return gettext('No route test on record');
        var parts = [interpolate(gettext('Last test: %(state)s'), {
            state: probe.state || gettext('unknown')
        }, true)];
        if (probe.http_status) parts.push('HTTP ' + probe.http_status);
        if (probe.items) parts.push(interpolate(gettext('%(count)s items'), { count: probe.items }, true));
        if (probe.reason) parts.push(probe.reason);
        return parts.join(' · ');
    },

    render_rows: function (response) {
        var self = this;
        var summary = response.summary || {};
        this.last_response = response;

        this.$filters.empty();
        var chips = [
            ['all', interpolate(gettext('All %(count)s'), { count: response.total }, true)],
            ['issues', interpolate(gettext('Needs attention %(count)s'), { count: summary.error || 0 }, true)],
            ['quiet', interpolate(gettext('Quiet %(count)s'), { count: summary.quiet || 0 }, true)],
            ['ok', interpolate(gettext('OK %(count)s'), { count: summary.ok || 0 }, true)],
            ['unknown', interpolate(gettext('No data %(count)s'), { count: summary.unknown || 0 }, true)]
        ];
        _.each(chips, function (chip) {
            var $chip = $('<button type="button" class="NB-feed-health-filter">')
                .attr('data-filter', chip[0])
                .attr('aria-pressed', self.state.filter === chip[0] ? 'true' : 'false')
                .text(chip[1]);
            if (self.state.filter === chip[0]) $chip.addClass('NB-active');
            self.$filters.append($chip);
        });

        this.$list.empty();
        if (!response.rows.length) {
            this.$list.append($('<div class="NB-feed-health-empty">')
                .text(this.state.query ? gettext('No subscriptions match that search.')
                    : (this.state.filter === 'all' ? gettext('No subscriptions yet.')
                        : gettext('Nothing in this view.'))));
        }

        _.each(response.rows, function (row) {
            var detail = [];
            if (row.errors_since_good) {
                detail.push(interpolate(gettext('%(count)s failed fetches'), {
                    count: row.errors_since_good
                }, true));
            }
            if (row.days_since_story !== null && row.days_since_story !== undefined) {
                detail.push(interpolate(gettext('last story %(days)s days ago'), {
                    days: row.days_since_story
                }, true));
            } else {
                detail.push(gettext('no story on record'));
            }
            if (row.days_since_update !== null && row.days_since_update !== undefined) {
                detail.push(interpolate(gettext('last checked %(days)s days ago'), {
                    days: row.days_since_update
                }, true));
            } else {
                detail.push(gettext('never checked'));
            }

            var $reasons = $('<ul class="NB-feed-health-reasons">');
            _.each(row.reasons || [], function (code) {
                var label = self.reason_label(code, row);
                if (label) $reasons.append($('<li>').text(label));
            });

            var $row = $('<div class="NB-feed-health-row">').attr('data-feed-id', row.feed_id);
            $row.append(
                $('<button type="button" class="NB-feed-health-row-open">')
                    .attr('data-feed-id', row.feed_id)
                    .append(
                        $('<span class="NB-feed-health-title">').text(row.feed_title || gettext('Untitled feed')),
                        $('<span class="NB-feed-health-address">').text(row.feed_address || ''),
                        $('<span class="NB-feed-health-detail">').text(detail.join(' · '))
                    ),
                $('<span class="NB-feed-health-status">')
                    .addClass('NB-feed-health-status-' + row.status)
                    .text(self.status_label(row.status)),
                $('<div class="NB-feed-health-reasons-wrap">').append($reasons)
            );

            var $test_row = $('<div class="NB-feed-health-probe-row">');
            if (NEWSBLUR.Globals && NEWSBLUR.Globals.is_staff) {
                $test_row.append($('<button type="button" class="NB-feed-health-test">')
                    .attr('data-feed-id', row.feed_id)
                    .attr('title', gettext('Tests the saved route only. Unsaved changes in feed settings are not used.'))
                    .text(gettext('Test saved route')));
            }
            var fresh = self.test_results ? self.test_results[row.feed_id] : null;
            $test_row.append($('<span class="NB-feed-health-probe">').text(self.probe_line(row.probe)));
            if (fresh) {
                $test_row.append($('<span class="NB-feed-health-fresh-test">').text(fresh));
            }
            $test_row.append($('<button type="button" class="NB-feed-health-details-toggle">')
                .attr('aria-expanded', 'false')
                .text(gettext('Details')));
            $row.append($test_row);

            // Details are rendered locally from the same server row; opening a
            // feed or story never starts a background fetch or an AI request.
            var route = row.route || {};
            var route_label = route.mode === 'proxy' ? gettext('Via proxy: ') + (route.profile_name || gettext('saved route'))
                : (route.mode === 'unavailable' ? gettext('Saved route unavailable') : gettext('Direct'));
            var $details = $('<div class="NB-feed-health-details NB-hidden">');
            var $actions = $('<div class="NB-feed-health-detail-actions">');
            $details.append(
                $('<p class="NB-feed-health-detail-line">').text(gettext('Address: ') + (row.feed_address || '')),
                $('<p class="NB-feed-health-detail-line">').text(
                    gettext('RSS fetch and parse: ') + self.status_label(row.status) +
                    (row.probe && row.probe.state ? ' · ' + self.probe_line(row.probe) : '')),
                $('<p class="NB-feed-health-detail-line">').text(gettext('Network route: ') + route_label),
                $('<p class="NB-feed-health-detail-line">').text(
                    gettext('Full text: not checked in this panel. Open an article and choose Full text to check it.')),
                $('<p class="NB-feed-health-detail-line">').text(
                    gettext('Images: not checked in this panel. Open an article to check image loading and its actual reason.')),
                $('<p class="NB-feed-health-detail-line">').text(
                    gettext('Next: open the feed to refresh it or edit its address; staff can change the saved route in feed settings. This panel never starts extra fetches or AI requests.'))
            );
            if (route.mode === 'unavailable') {
                $details.append($('<p class="NB-feed-health-detail-line">').text(
                    gettext('Ask an administrator to configure or enable a network route for this feed.')));
            }
            if (row.latest_story_hash) {
                $actions.append($('<a target="_blank" rel="noopener noreferrer" class="NB-feed-health-check-latest">')
                    .attr('href', '/site/' + row.feed_id + '/?story=' + encodeURIComponent(row.latest_story_hash))
                    .text(gettext('Check latest story (RSS, full text, images)')));
            } else {
                $actions.append($('<span class="NB-feed-health-no-sample">').text(
                    gettext('No story sample is available yet. Refresh the feed first.')));
            }
            $details.append($actions);
            $row.append($details);
            self.$list.append($row);
        });

        this.render_footer(response);
    },

    render_footer: function (response) {
        var self = this;
        this.$footer.empty();
        var start = response.rows.length ? (response.page - 1) * response.per_page + 1 : 0;
        var end = (response.page - 1) * response.per_page + response.rows.length;
        this.$footer.append($('<span class="NB-feed-health-range">').text(
            response.filtered_total
                ? interpolate(gettext('%(start)s–%(end)s of %(total)s'), {
                    start: start, end: end, total: response.filtered_total
                }, true)
                : ''
        ));
        var $nav = $('<span class="NB-feed-health-pagination">');
        $nav.append($('<button type="button" class="NB-feed-health-page NB-feed-health-prev">')
            .attr('data-page', response.page - 1)
            .prop('disabled', response.page <= 1)
            .text(gettext('Previous')));
        $nav.append($('<span class="NB-feed-health-page-label">').text(
            interpolate(gettext('Page %(page)s of %(count)s'), {
                page: response.page, count: response.page_count
            }, true)
        ));
        $nav.append($('<button type="button" class="NB-feed-health-page NB-feed-health-next">')
            .attr('data-page', response.page + 1)
            .prop('disabled', response.page >= response.page_count)
            .text(gettext('Next')));
        $nav.on('click', '.NB-feed-health-page', function (e) {
            e.preventDefault();
            var page = parseInt($(this).attr('data-page'), 10);
            if (!$(this).prop('disabled') && page >= 1) {
                self.state.page = page;
                self.fetch();
            }
        });
        this.$footer.append($nav);
    },

    test_route: function (feed_id) {
        var self = this;
        if (!feed_id) return;
        var $button = this.$list.find('.NB-feed-health-test[data-feed-id="' + feed_id + '"]');
        $button.prop('disabled', true);
        NEWSBLUR.assets.make_request(NEWSBLUR.URLs['test-feed-network-route'], {
            feed_id: feed_id
        }, function (data) {
            $button.prop('disabled', false);
            if (!data) return;
            if (data.code !== 1) {
                self.test_results[feed_id] = data.message || gettext('Could not test this route.');
                self.render_rows(self.last_response);
                return;
            }
            var route = data.route || {};
            var route_name = route.mode === 'proxy' ? (route.profile_name || gettext('saved proxy route')) : (route.mode || gettext('direct'));
            var line;
            if (data.reachable && data.rss_state === 'valid') {
                line = interpolate(gettext('Fresh test on %(route)s: reachable (HTTP %(status)s), valid feed with %(count)s items.'), {
                    route: route_name, status: data.http_status || '—', count: data.rss_items || 0
                }, true);
            } else if (data.reachable && data.rss_state === 'valid_empty') {
                line = interpolate(gettext('Fresh test on %(route)s: reachable (HTTP %(status)s), valid feed with no items.'), {
                    route: route_name, status: data.http_status || '—'
                }, true);
            } else if (data.reachable) {
                line = interpolate(gettext('Fresh test on %(route)s: reachable (HTTP %(status)s), feed parse incomplete or invalid (%(reason)s).'), {
                    route: route_name, status: data.http_status || '—',
                    reason: data.rss_reason || data.rss_state || gettext('unknown')
                }, true);
            } else {
                line = interpolate(gettext('Fresh test on %(route)s: unreachable (%(error)s).'), {
                    route: route_name,
                    error: data.error || data.reason || data.rss_reason || gettext('unknown error')
                }, true);
            }
            self.test_results[feed_id] = line;
            self.fetch();
        }, function (data) {
            $button.prop('disabled', false);
            self.test_results[feed_id] = gettext('Fresh test could not run.');
            if (self.last_response) self.render_rows(self.last_response);
        });
    }
});
