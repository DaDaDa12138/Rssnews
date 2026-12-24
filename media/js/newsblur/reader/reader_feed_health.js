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
        'width': 780,
        'modal_container_class': 'NB-feed-health-container'
    };

    this.options = $.extend({}, defaults, options);
    this.model = NEWSBLUR.assets;
    this.state = { filter: 'all', query: this.options.query || '', sort: 'worst', page: 1, per_page: 25 };
    this.request_seq = 0;
    this.test_results = {};
    this.refresh_jobs = {};
    this.refresh_status = {};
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
        this.$summary = $.make('div', { className: 'NB-feed-health-summary' });
        this.$list = $.make('div', { className: 'NB-feed-health-list' });
        this.$footer = $.make('div', { className: 'NB-feed-health-footer' });

        this.$body = $.make('div', { className: 'NB-feed-health-body' }, [
            this.$summary,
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
        this.$modal.on('click', '.NB-feed-health-row-open, .NB-feed-health-details-open', function (e) {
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
        this.$modal.on('click', '.NB-feed-health-refresh', function (e) {
            e.preventDefault();
            e.stopPropagation();
            self.refresh_feed($(this).attr('data-feed-id'));
        });
        this.$modal.on('click', '.NB-feed-health-retry-fulltext', function (e) {
            e.preventDefault();
            e.stopPropagation();
            self.retry_fulltext($(this));
        });
        this.$modal.on('click', '.NB-feed-health-settings', function (e) {
            e.preventDefault();
            e.stopPropagation();
            var $button = $(this);
            var feed_id = parseInt($button.attr('data-feed-id'), 10);
            if (!feed_id) return;
            var feed_title = $button.closest('.NB-feed-health-row').find('.NB-feed-health-title').text();
            $.modal.close();
            setTimeout(function () {
                var feed = NEWSBLUR.assets.get_feed(feed_id);
                if (!feed) {
                    NEWSBLUR.assets.temp_feeds.add({id: feed_id, feed_title: feed_title, num_subscribers: 0});
                } else if (!feed.get('feed_title')) {
                    feed.set('feed_title', feed_title);
                }
                NEWSBLUR.reader.open_feed_exception_modal(feed_id);
            }, 200);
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
            self.resize();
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
                self.resize();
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
        this.resize();
    },

    resize: function () {
        var self = this;
        if (this._resize_timer) clearTimeout(this._resize_timer);
        this._resize_timer = setTimeout(function () {
            if (self.flags && !self.flags.open) return;
            try {
                $.modal.resize();
            } catch (e) {
                // A dialog closed between the async render and this callback.
            }
        }, 0);
    },

    format_time: function (value) {
        if (!value) return gettext('never');
        var date = new Date(value);
        if (isNaN(date.getTime())) return value;
        var lang = (document.documentElement.lang || '').toLowerCase();
        try {
            return date.toLocaleString(lang.indexOf('zh') === 0 ? 'zh-CN' : undefined, {
                year: 'numeric', month: 'numeric', day: 'numeric',
                hour: '2-digit', minute: '2-digit'
            });
        } catch (e) {
            return date.toISOString();
        }
    },

    current_result_label: function (code) {
        switch (code) {
            case 'parser_error': return gettext('Parser error');
            case 'parser_fallback': return gettext('Parser fell back to Python');
            case 'parser_ok': return gettext('Parser completed');
            case 'probe_failed': return gettext('Route test failed');
            case 'route_unavailable': return gettext('Saved route unavailable');
            case 'fetch_error': return gettext('Fetch failed');
            case 'fetch_ok': return gettext('Fetch completed');
            case 'probe_ok': return gettext('Route test succeeded; no fetch yet');
            case 'observed': return gettext('Observed; no parser result yet');
            case 'not_run': return gettext('Not run yet');
            default: return gettext('Unknown');
        }
    },

    outcome_label: function (row) {
        var code = row.latest_outcome || 'unknown';
        switch (code) {
            case 'new_articles':
                return interpolate(gettext('New articles: %(count)s'), { count: row.latest_new || 0 }, true);
            case 'updated_articles':
                return interpolate(gettext('Updated articles: %(count)s'), { count: row.latest_updated || 0 }, true);
            case 'no_new_articles': return gettext('No new articles');
            case 'not_modified': return gettext('Not modified (304)');
            case 'request_failed': return gettext('Request failed');
            case 'parse_failed': return gettext('Parse failed');
            case 'ingest_failed': return gettext('Ingest failed');
            case 'partial': return gettext('Partially ingested');
            case 'lease_lost': return gettext('Lease lost; partial ingest');
            case 'unknown': return gettext('Not observed');
            default: return gettext('Unknown');
        }
    },

    next_action_label: function (code) {
        if (code === 'retry') return gettext('You can retry the refresh');
        if (code === 'route_settings') return gettext('Check the saved network route');
        if (code === 'none') return gettext('No action needed');
        return gettext('Wait for the next refresh');
    },

    recovery_line: function (row) {
        if (row.status === 'unknown') {
            return gettext('No fetch has been observed yet. The first scheduled check will establish a baseline.');
        }
        if (row.next_action === 'route_settings') {
            return gettext('Fetching is blocked by the saved network route. Check the route in feed settings.');
        }
        if (row.next_action === 'retry') {
            return gettext('The last fetch failed. Retry after the cooldown; if it keeps failing, check the source address or route.');
        }
        if (row.status === 'quiet') {
            return gettext('The source is reachable but has not produced a new story recently. Wait for the next scheduled check.');
        }
        if (row.status === 'error') {
            return gettext('The last check failed. Open the details to see whether the address, route, or parser needs attention.');
        }
        return gettext('The last fetch and parse succeeded. No action is needed.');
    },

    attempt_source_label: function (code) {
        if (code === 'forced') return gettext('forced');
        if (code === 'scheduled') return gettext('scheduled');
        if (code === 'probe') return gettext('probe');
        if (code === 'replay') return gettext('replay');
        return gettext('unknown');
    },

    observation_label: function (row) {
        if (row.observation_state === 'observed') return gettext('Observed recently');
        if (row.observation_state === 'historical') return gettext('Historically healthy; recently unobserved');
        return gettext('Not verified');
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
                    reason: this.probe_reason_label(probe.reason) || gettext('invalid')
                }, true);
            case 'probe_incomplete':
                return interpolate(gettext('Last test got an incomplete feed (%(reason)s)'), {
                    reason: this.probe_reason_label(probe.reason) || gettext('incomplete')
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

    probe_state_label: function (state) {
        if (state === 'valid') return gettext('valid feed');
        if (state === 'valid_empty') return gettext('valid feed, no items');
        if (state === 'incomplete') return gettext('incomplete or truncated');
        if (state === 'invalid') return gettext('not a valid feed');
        if (state === 'not_attempted') return gettext('not tested');
        return gettext('unknown');
    },

    probe_reason_label: function (reason) {
        var labels = {
            route_unavailable: gettext('saved network route unavailable'),
            blocked_url: gettext('address blocked by URL safety checks'),
            timeout: gettext('timed out'),
            tls_error: gettext('TLS error'),
            connection_error: gettext('connection error'),
            network_error: gettext('network error'),
            http_403: gettext('HTTP 403 forbidden'),
            http_429: gettext('HTTP 429 rate limited'),
            http_5xx: gettext('server error'),
            http_redirect: gettext('redirect not followed'),
            http_error: gettext('HTTP error'),
            truncated_body: gettext('body truncated at the size cap'),
            body_too_large: gettext('body too large to verify'),
            bozo_but_entries: gettext('parse warning, some items found'),
            invalid_xml: gettext('invalid XML'),
            not_a_feed: gettext('not a feed'),
            empty_response: gettext('empty response'),
            feed_has_no_items: gettext('feed has no items'),
            not_modified: gettext('not modified'),
            parser_unavailable: gettext('parser unavailable')
        };
        return labels[reason] || '';
    },

    probe_line: function (probe) {
        if (!probe || !probe.tested_at) return gettext('No route test on record');
        var state_label = this.probe_state_label(probe.state);
        if (probe.reachable === null || probe.reachable === undefined) {
            if (probe.tested_at) state_label = gettext('reachability unknown');
        } else if (!probe.reachable) {
            state_label = gettext('unreachable');
        } else if (probe.state === 'not_attempted') {
            state_label = probe.reason === 'not_modified' ? gettext('not modified') : gettext('reachable, not verified');
        }
        var parts = [interpolate(gettext('Last test: %(state)s'), {
            state: state_label
        }, true)];
        if (probe.http_status) parts.push('HTTP ' + probe.http_status);
        if (probe.items) parts.push(interpolate(gettext('%(count)s items'), { count: probe.items }, true));
        var reason = this.probe_reason_label(probe.reason);
        if (reason) parts.push(reason);
        return parts.join(' · ');
    },

    render_rows: function (response) {
        var self = this;
        var summary = response.summary || {};
        this.last_response = response;

        this.$filters.empty();
        this.$summary.text(interpolate(
            gettext('%(active)s active subscriptions · %(inactive)s inactive · %(errors)s need attention · %(quiet)s quiet · %(unknown)s not yet checked'),
            {
                active: response.total || 0,
                inactive: summary.inactive_total || 0,
                errors: summary.error || 0,
                quiet: summary.quiet || 0,
                unknown: summary.unknown || 0
            }, true
        ));
        var chips = [
            ['all', interpolate(gettext('All %(count)s'), { count: response.total }, true)],
            ['attention', interpolate(gettext('Needs attention or quiet %(count)s'), { count: (summary.error || 0) + (summary.quiet || 0) }, true)],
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
                    .attr('data-observation', row.observation_state || 'never')
                    .attr('title', self.observation_label(row))
                    .text(self.status_label(row.status)),
                $('<div class="NB-feed-health-reasons-wrap">').append($reasons)
            );

            var parser_quick = '';
            if (row.parser) {
                var quick_parser = row.parser;
                var quick_label;
                if (quick_parser.mode !== 'python' && !quick_parser.eligible) {
                    quick_label = gettext('Not in parser allowlist');
                } else if (quick_parser.used === 'rust_canary') {
                    quick_label = gettext('Rust canary');
                } else if (quick_parser.mode === 'shadow') {
                    quick_label = gettext('Shadow comparison');
                } else if (quick_parser.mode === 'rust_first' || quick_parser.used === 'rust_first') {
                    quick_label = gettext('Rust first');
                } else {
                    quick_label = gettext('Python');
                }
                parser_quick = (quick_parser.current === false ? gettext('Last parser sample (not current): ') : gettext('Feed parser: ')) + quick_label;
                if (quick_parser.mode === 'shadow' && quick_parser.eligible) {
                    parser_quick += ' · ' + (quick_parser.rust_ok
                        ? gettext('Rust parse ok; Python writes')
                        : gettext('Rust parse failed; Python writes'));
                } else if (quick_parser.mode === 'rust_canary' && quick_parser.eligible) {
                    parser_quick += ' · ' + (quick_parser.used === 'rust_canary'
                        ? gettext('strict parity; Rust result used')
                        : gettext('Python writes'));
                    if (quick_parser.fallback) {
                        parser_quick += ' · ' + gettext('fell back to Python');
                    }
                } else if (quick_parser.mode === 'rust_first' && quick_parser.eligible) {
                    parser_quick += ' · ' + (quick_parser.used === 'rust_first'
                        ? gettext('Rust result used')
                        : gettext('Python writes'));
                    if (quick_parser.fallback) {
                        parser_quick += ' · ' + gettext('fell back to Python');
                    }
                }
                if (quick_parser.ingest) {
                    parser_quick += ' · ' + (quick_parser.ingest.ok
                        ? gettext('ingest ok')
                        : gettext('ingest not confirmed'));
                    if (quick_parser.ingest_attempt_matches === false) {
                        parser_quick += ' · ' + gettext('ingest attempt mismatch');
                    }
                }
                if (quick_parser.mismatches && quick_parser.mismatches.length) {
                    parser_quick += ' · ' + gettext('differences: ') + quick_parser.mismatches.length;
                }
                if (quick_parser.stale) {
                    parser_quick += ' · ' + gettext('stale');
                }
            }
            var attempt_at = row.last_attempt_at;
            var checked_ok = row.last_checked_ok || row.last_success;
            var lifecycle = gettext('Last fetch attempt: ') +
                self.format_time(attempt_at) +
                (row.last_attempt_source ? ' (' + self.attempt_source_label(row.last_attempt_source) + ')' : '') +
                ' · ' + gettext('Last successful update/check: ') +
                self.format_time(checked_ok) +
                ' · ' + gettext('Current result: ') +
                self.outcome_label(row);
            var short_lifecycle = gettext('Last fetch attempt: ') + self.format_time(attempt_at) +
                ' · ' + gettext('Last successful update/check: ') + self.format_time(checked_ok);
            $row.append($('<div class="NB-feed-health-lifecycle">').text(short_lifecycle));
            var ingest_at = row.last_content_ingest_success
                ? gettext('Last content ingest: ') + self.format_time(row.last_content_ingest_success)
                : gettext('Last content ingest: not observed');
            $row.append($('<div class="NB-feed-health-outcome">').text(
                ingest_at + ' · ' +
                gettext('Current result: ') + self.outcome_label(row) + ' · ' +
                gettext('Next: ') + self.next_action_label(row.next_action)));
            if (parser_quick) {
                $row.append($('<div class="NB-feed-health-parser-summary">').text(parser_quick));
            }
            if (row.status !== 'ok' || row.next_action !== 'none') {
                $row.append($('<div class="NB-feed-health-recovery">').text(self.recovery_line(row)));
            }

            var $test_row = $('<div class="NB-feed-health-probe-row">');
            $test_row.append($('<button type="button" class="NB-feed-health-refresh">')
                .attr('data-feed-id', row.feed_id)
                .attr('title', gettext('Fetches this feed now on the normal feed worker. It does not change its saved route.'))
                .text(self.refresh_status[row.feed_id] && self.refresh_status[row.feed_id].running
                    ? gettext('Refreshing…') : gettext('Refresh feed')));
            if (NEWSBLUR.Globals && NEWSBLUR.Globals.is_staff) {
                $test_row.append($('<button type="button" class="NB-feed-health-test">')
                    .attr('data-feed-id', row.feed_id)
                    .attr('title', gettext('Tests the saved route only. Unsaved changes in feed settings are not used.'))
                    .text(gettext('Test saved route')));
            }
            var fresh = self.test_results ? self.test_results[row.feed_id] : null;
            if (fresh) {
                $test_row.append($('<span class="NB-feed-health-fresh-test">').text(fresh));
            }
            $test_row.append($('<button type="button" class="NB-feed-health-details-toggle">')
                .attr('aria-expanded', 'false')
                .text(gettext('Details')));
            $row.append($test_row);
            var refresh_state = self.refresh_status[row.feed_id];
            if (refresh_state && refresh_state.message) {
                $row.append($('<div class="NB-feed-health-refresh-status">')
                    .attr('data-state', refresh_state.state || '')
                    .text(refresh_state.message));
            }

            // Details are rendered locally from the same server row; opening a
            // feed or story never starts a background fetch or an AI request.
            var route = row.route || {};
            var route_label = route.mode === 'proxy' ? gettext('Via proxy: ') + (route.profile_name || gettext('saved route'))
                : (route.mode === 'unavailable' ? gettext('Saved route unavailable') : gettext('Direct'));
            var $details = $('<div class="NB-feed-health-details NB-hidden">');
            var $actions = $('<div class="NB-feed-health-detail-actions">');
            $actions.append(
                $('<button type="button" class="NB-feed-health-details-open">')
                    .attr('data-feed-id', row.feed_id)
                    .text(gettext('Open feed')),
                $('<button type="button" class="NB-feed-health-settings">')
                    .attr('data-feed-id', row.feed_id)
                    .text(gettext('Feed settings'))
            );
            $details.append(
                $('<p class="NB-feed-health-detail-line">').text(lifecycle),
                $('<p class="NB-feed-health-detail-line">').text(
                    gettext('Observation: ') + self.observation_label(row) +
                    (row.probe && row.probe.state ? ' · ' + self.probe_line(row.probe) : '')),
                $('<p class="NB-feed-health-detail-line">').text(gettext('Address: ') + (row.feed_address || '')),
                $('<p class="NB-feed-health-detail-line">').text(
                    gettext('RSS fetch and parse: ') + self.status_label(row.status) +
                    (row.probe && row.probe.state ? ' · ' + self.probe_line(row.probe) : '')),
                $('<p class="NB-feed-health-detail-line">').text(gettext('Network route: ') + route_label)
            );
            if (row.parser) {
                var parser = row.parser;
                var parser_label;
                if (parser.mode !== 'python' && !parser.eligible) {
                    parser_label = gettext('Not in parser allowlist');
                } else if (parser.used === 'rust_canary') {
                    parser_label = gettext('Rust canary');
                } else if (parser.mode === 'shadow') {
                    parser_label = gettext('Shadow comparison');
                } else if (parser.mode === 'rust_first' || parser.used === 'rust_first') {
                    parser_label = gettext('Rust first');
                } else {
                    parser_label = gettext('Python');
                }
                var parser_line = (parser.current === false ? gettext('Last parser sample (not current): ') : gettext('Feed parser: ')) + parser_label;
                if (parser.mode === 'shadow' && parser.eligible) {
                    parser_line += parser.rust_ok
                        ? ' · ' + gettext('Rust parse ok; Python writes')
                        : ' · ' + gettext('Rust parse failed; Python writes');
                } else if (parser.mode === 'rust_canary' && parser.eligible) {
                    parser_line += parser.used === 'rust_canary'
                        ? ' · ' + gettext('strict parity; Rust result used')
                        : ' · ' + gettext('Python writes');
                    if (parser.fallback) {
                        parser_line += ' · ' + gettext('fell back to Python');
                    }
                } else if (parser.mode === 'rust_first' && parser.eligible) {
                    parser_line += parser.used === 'rust_first'
                        ? ' · ' + gettext('Rust result used')
                        : ' · ' + gettext('Python writes');
                    if (parser.fallback) {
                        parser_line += ' · ' + gettext('fell back to Python');
                    }
                }
                if (parser.ingest) {
                    parser_line += ' · ' + (parser.ingest.ok
                        ? gettext('ingest ok')
                        : gettext('ingest not confirmed'));
                    if (parser.ingest_attempt_matches === false) {
                        parser_line += ' · ' + gettext('ingest attempt mismatch');
                    }
                }
                if (parser.error) {
                    parser_line += ' · ' + parser.error;
                }
                if (parser.mismatches && parser.mismatches.length) {
                    parser_line += ' · ' + gettext('differences: ') + parser.mismatches.join(', ');
                }
                $details.append($('<p class="NB-feed-health-detail-line NB-feed-health-parser-line">').text(parser_line));

                var meta_line = gettext('Parser check: ') + (parser.checked_at ? self.format_time(parser.checked_at) : gettext('not sampled'));
                if (parser.age_seconds !== null && parser.age_seconds !== undefined) {
                    meta_line += ' · ' + Math.max(0, Math.round(parser.age_seconds / 60)) + ' ' + gettext('min ago');
                }
                if (parser.source === 'refresh') {
                    meta_line += ' · ' + gettext('actual refresh');
                }
                if (parser.attempt_id) {
                    meta_line += ' · attempt ' + parser.attempt_id.slice(0, 8);
                }
                if (parser.schema_matches === false) {
                    meta_line += ' · ' + gettext('old protocol');
                }
                if (parser.runtime_matches === false) {
                    meta_line += ' · ' + gettext('old runtime');
                }
                if (parser.stale) {
                    meta_line += ' · ' + gettext('stale');
                }
                if (parser.binary_sha256) {
                    meta_line += ' · sha256 ' + parser.binary_sha256.slice(0, 12);
                }
                $details.append($('<p class="NB-feed-health-detail-line NB-feed-health-parser-meta">').text(meta_line));
            }
            if (row.latest_sample) {
                var sample = row.latest_sample;
                var source = sample.content_source === 'saved_fulltext'
                    ? gettext('saved full text')
                    : (sample.content_source === 'rss' ? gettext('RSS body') : gettext('no stored body'));
                var cached = sample.cached_fulltext || {};
                var quality = cached.quality || {};
                var verification = cached.verification || '';
                var verification_label = verification === 'verified'
                    ? gettext('verified')
                    : (verification === 'metadata_only'
                        ? gettext('fingerprint recorded, not re-read in this panel')
                        : (verification === 'unverified_legacy'
                            ? gettext('legacy copy, verification pending')
                            : (verification === 'invalid'
                                ? gettext('invalid; will be re-fetched')
                                : gettext('not verified'))));
                var cached_line = cached.available
                    ? interpolate(gettext('Cached full text: saved; %(verification)s; quality score %(score)s, %(paragraphs)s paragraphs, %(chars)s characters.'), {
                        verification: verification_label,
                        score: (quality.score !== null && quality.score !== undefined) ? quality.score : '—',
                        paragraphs: (quality.paragraphs !== null && quality.paragraphs !== undefined) ? quality.paragraphs : '—',
                        chars: (quality.chars !== null && quality.chars !== undefined) ? quality.chars : '—'
                    }, true)
                    : (verification === 'invalid'
                        ? interpolate(gettext('Cached full text: invalid; %(reason)s'), {
                            reason: self.fulltext_reason_label(cached.reason)
                        }, true)
                        : gettext('Cached full text: none stored yet.'));
                $details.append(
                    $('<p class="NB-feed-health-detail-line">').text(
                        gettext('Latest story sample: ') + (sample.story_title || '') +
                        (sample.story_date ? ' · ' + self.format_time(sample.story_date) : '')),
                    $('<p class="NB-feed-health-detail-line">').text(gettext('Stored content: ') + source),
                    $('<p class="NB-feed-health-detail-line">').text(cached_line),
                    $('<p class="NB-feed-health-detail-line NB-feed-health-fulltext-line">').text(
                        gettext('Full-text fetch: ') + self.fulltext_status_label(cached.status) +
                        (cached.reason ? ' · ' + self.fulltext_reason_label(cached.reason) : '') +
                        (cached.fetched_at ? ' · ' + cached.fetched_at : '') +
                        (cached.available ? '' : ' · ' + gettext('no saved full text'))),
                    $('<p class="NB-feed-health-detail-line">').text(
                        sample.image_count
                            ? interpolate(gettext('Image candidates stored: %(count)s; image decoding is not checked in this panel.'), {count: sample.image_count}, true)
                            : gettext('No image candidates stored; image decoding is not checked in this panel.'))
                );
            } else {
                $details.append($('<p class="NB-feed-health-detail-line">').text(
                    gettext('No story sample is stored yet. Refresh the feed first.')));
            }
            $details.append(
                $('<p class="NB-feed-health-detail-line">').text(
                    gettext('Per-article full text and image loading are checked when you open an article; this panel does not start extra fetches.')),
                $('<p class="NB-feed-health-detail-line">').text(
                    gettext('Next: open the feed to refresh it or edit its address; staff can change the saved route in feed settings. This panel never starts extra fetches or AI requests.'))
            );
            if (route.mode === 'unavailable') {
                $details.append($('<p class="NB-feed-health-detail-line">').text(
                    gettext('Ask an administrator to configure or enable a network route for this feed.')));
            }
            if (row.latest_story_hash) {
                $actions.append($('<button type="button" class="NB-feed-health-retry-fulltext">')
                    .attr('data-story-hash', row.latest_story_hash)
                    .text(gettext('Retry full text for latest story')));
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

    fulltext_status_label: function (status) {
        var labels = {
            saved: gettext('saved'), failed: gettext('not saved'),
            refresh_failed: gettext('refresh failed'), kept_existing: gettext('kept existing full text'),
            rss_kept: gettext('kept RSS body')
        };
        return labels[status] || status || gettext('not attempted');
    },

    fulltext_reason_label: function (reason) {
        var labels = {
            blocked: gettext('the publisher blocked the request'),
            http_error: gettext('the publisher returned an error'),
            timeout: gettext('the request timed out'),
            consent_wall: gettext('the publisher showed a consent wall'),
            unsafe_url: gettext('the link is not a safe public URL'),
            route_unavailable: gettext('the configured network route is unavailable'),
            network_error: gettext('a network error occurred'),
            no_candidates: gettext('no article text could be extracted'),
            quality_not_better: gettext('the extracted text was not better than the RSS body'),
            existing_better: gettext('the saved full text is better than the new copy'),
            rss_better: gettext('the RSS body is better than the extracted copy'),
            empty_rss: gettext('the RSS body was empty'),
            newsletter: gettext('newsletter full text'),
            refresh_better: gettext('the new copy is better'),
            cache_invalid: gettext('the saved copy failed its fingerprint check'),
            cache_unreadable: gettext('the saved copy could not be decompressed'),
            cache_empty: gettext('the saved copy is empty'),
            cache_digest_mismatch: gettext('the saved copy does not match its recorded fingerprint'),
            cache_too_large: gettext('the saved copy is too large to read safely'),
            http_permanent: gettext('the publisher refused the request (permanent HTTP error)')
        };
        return labels[reason] || reason || '';
    },

    retry_fulltext: function ($button) {
        var self = this;
        var story_hash = $button.attr('data-story-hash');
        if (!story_hash || $button.prop('disabled')) return;
        $button.prop('disabled', true).text(gettext('Fetching full text…'));
        $.ajax({
            url: NEWSBLUR.URLs['original-text'],
            type: 'GET',
            data: { story_hash: story_hash, force: 1 },
            dataType: 'json',
            success: function (data) {
                var meta = (data && data.original_text_meta) || {};
                var message;
                if (data && data.original_text) {
                    message = gettext('Full text saved.');
                } else if (data && data.failed) {
                    message = gettext('No full text saved: ') + self.fulltext_reason_label(meta.reason || data.reason || '');
                } else {
                    message = gettext('No full text returned.');
                }
                $button.prop('disabled', false).text(gettext('Retry full text for latest story'));
                var $row = $button.closest('.NB-feed-health-row');
                $row.find('.NB-feed-health-fulltext-status').remove();
                $row.find('.NB-feed-health-details').append(
                    $('<p class="NB-feed-health-detail-line NB-feed-health-fulltext-status">').text(message)
                );
            },
            error: function () {
                $button.prop('disabled', false).text(gettext('Retry full text for latest story'));
                var $row = $button.closest('.NB-feed-health-row');
                $row.find('.NB-feed-health-fulltext-status').remove();
                $row.find('.NB-feed-health-details').append(
                    $('<p class="NB-feed-health-detail-line NB-feed-health-fulltext-status">').text(
                        gettext('Could not fetch full text. Try again later.')
                    )
                );
            }
        });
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

    refresh_message: function (state, job, error_code) {
        if (state === 'queued') return gettext('Refresh queued…');
        if (state === 'running') return gettext('Refreshing feed…');
        if (state === 'done') {
            return job && job.ok
                ? gettext('Refresh finished. The feed fetch succeeded.')
                : gettext('Refresh finished, but the feed fetch still failed. Open the feed for details.');
        }
        var code = error_code || (job && job.error_code) || '';
        if (code === 'timeout') return gettext('Refresh timed out. The feed was not changed.');
        if (code === 'route_unavailable') return gettext('The saved network route is unavailable.');
        if (code === 'queue_unavailable') return gettext('The refresh could not be queued.');
        if (code === 'rate_limited') return gettext('Please wait a few seconds before refreshing again.');
        if (code === 'unauthorized') return gettext('This subscription is no longer active.');
        return gettext('Refresh failed. You can retry in a moment.');
    },

    update_refresh_ui: function (feed_id) {
        var status = this.refresh_status[feed_id] || {};
        var $row = this.$list.find('.NB-feed-health-row[data-feed-id="' + feed_id + '"]');
        if (!$row.length) return;
        $row.find('.NB-feed-health-refresh')
            .prop('disabled', !!status.running)
            .text(status.running ? gettext('Refreshing…') : gettext('Refresh feed'));
        var $status = $row.find('.NB-feed-health-refresh-status');
        if (!$status.length) {
            $status = $('<div class="NB-feed-health-refresh-status">');
            $row.find('.NB-feed-health-probe-row').after($status);
        }
        $status.attr('data-state', status.state || '').text(status.message || '');
    },

    refresh_feed: function (feed_id) {
        var self = this;
        feed_id = parseInt(feed_id, 10);
        if (!feed_id) return;
        var current = this.refresh_status[feed_id];
        if (current && current.running) return;
        this.refresh_status[feed_id] = {
            running: true, state: 'queued', message: this.refresh_message('queued')
        };
        this.update_refresh_ui(feed_id);
        NEWSBLUR.assets.make_request(NEWSBLUR.URLs['feed-health-refresh'], {
            feed_id: feed_id
        }, function (data) {
            if (!data || data.code !== 1) {
                self.refresh_status[feed_id] = {
                    running: false, state: 'failed',
                    message: (data && data.message) || gettext('Refresh could not be queued.')
                };
                self.update_refresh_ui(feed_id);
                return;
            }
            self.refresh_jobs[feed_id] = data.job_id;
            self.poll_refresh(feed_id, data.job_id);
        }, function (error) {
            self.refresh_status[feed_id] = {
                running: false, state: 'failed',
                message: (error && error.message) || gettext('Refresh could not be queued.')
            };
            self.update_refresh_ui(feed_id);
        }, { request_type: 'POST', retry: false, preventDoubleRequests: true });
    },

    poll_refresh: function (feed_id, job_id) {
        var self = this;
        if (this.refresh_timers && this.refresh_timers[feed_id]) clearTimeout(this.refresh_timers[feed_id]);
        this.refresh_timers = this.refresh_timers || {};
        this.refresh_timers[feed_id] = setTimeout(function () {
            if (self.flags && !self.flags.open) return;
            NEWSBLUR.assets.make_request(NEWSBLUR.URLs['feed-health-refresh'], {
                job_id: job_id
            }, function (data) {
                if (!data || data.code !== 1) {
                    self.refresh_status[feed_id] = {
                        running: false, state: 'failed',
                        message: (data && data.message) || gettext('The refresh job expired.')
                    };
                    self.update_refresh_ui(feed_id);
                    return;
                }
                var job = data.job || {};
                var state = job.state || data.state || 'running';
                var running = state === 'queued' || state === 'running';
                self.refresh_status[feed_id] = {
                    running: running,
                    state: state,
                    message: self.refresh_message(state, job, job.error_code)
                };
                if (running) {
                    self.poll_refresh(feed_id, job_id);
                    self.update_refresh_ui(feed_id);
                } else {
                    delete self.refresh_jobs[feed_id];
                    self.fetch();
                }
            }, function (error) {
                self.refresh_status[feed_id] = {
                    running: false, state: 'failed',
                    message: (error && error.message) || gettext('Could not read the refresh result.')
                };
                self.update_refresh_ui(feed_id);
            }, { request_type: 'POST', retry: false, preventDoubleRequests: true });
        }, 1200);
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
            var route = data.network_route || {};
            var route_name = route.mode === 'proxy' ? (route.profile_name || gettext('saved proxy route')) : (route.mode || data.route || gettext('direct'));
            var line;
            if (data.reachable && data.rss_state === 'valid') {
                line = interpolate(gettext('Fresh test on %(route)s: reachable (HTTP %(status)s), valid feed with %(count)s items.'), {
                    route: route_name, status: data.http_status || '—', count: data.rss_items || 0
                }, true);
            } else if (data.reachable && data.rss_state === 'valid_empty') {
                line = interpolate(gettext('Fresh test on %(route)s: reachable (HTTP %(status)s), valid feed with no items.'), {
                    route: route_name, status: data.http_status || '—'
                }, true);
            } else if (data.reachable && data.rss_state === 'not_attempted' && data.rss_reason === 'http_redirect') {
                line = interpolate(gettext('Fresh test on %(route)s: reachable (HTTP %(status)s), redirect not followed so the feed was not verified.'), {
                    route: route_name, status: data.http_status || '—'
                }, true);
            } else if (data.reachable && data.rss_state === 'not_attempted' && data.rss_reason === 'not_modified') {
                line = interpolate(gettext('Fresh test on %(route)s: reachable (HTTP %(status)s), not modified; the saved feed was not parsed.'), {
                    route: route_name, status: data.http_status || '—'
                }, true);
            } else if (data.reachable === null || data.reachable === undefined) {
                line = interpolate(gettext('Fresh test on %(route)s: reachability unknown (HTTP %(status)s), feed parse incomplete (%(reason)s).'), {
                    route: route_name, status: data.http_status || '—',
                    reason: self.probe_reason_label(data.rss_reason) || data.rss_reason || gettext('unknown')
                }, true);
            } else if (data.reachable) {
                line = interpolate(gettext('Fresh test on %(route)s: reachable (HTTP %(status)s), feed parse incomplete or invalid (%(reason)s).'), {
                    route: route_name, status: data.http_status || '—',
                    reason: self.probe_reason_label(data.rss_reason) || data.rss_reason || data.rss_state || gettext('unknown')
                }, true);
            } else {
                line = interpolate(gettext('Fresh test on %(route)s: unreachable (%(error)s).'), {
                    route: route_name,
                    error: data.error || data.reason || data.rss_reason || gettext('unknown error')
                }, true);
            }
            self.test_results[feed_id] = line;
            self.fetch();
        }, function (error) {
            $button.prop('disabled', false);
            self.test_results[feed_id] = (error && error.message) || gettext('Fresh test could not run.');
            if (self.last_response) self.render_rows(self.last_response);
        });
    }
});
