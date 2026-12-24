// reader_fulltext_jobs.js: shared selection + job panel for explicit full-text
// preparation. The reader toolbar, grid cards and the digest preview all use
// the same endpoint and the same owner-scoped job cache.

(function () {
    'use strict';

    function t(message, vars) {
        var text = gettext(message);
        if (vars && window.interpolate) return window.interpolate(text, vars, true);
        return text;
    }

    function status_label(status) {
        var labels = {
            queued: t('Queued'),
            running: t('Running'),
            saved: t('Newly saved'),
            existing_fulltext: t('Already saved'),
            blocked: t('Blocked'),
            no_fulltext: t('No full text'),
            not_attempted: t('Not attempted'),
            timeout: t('Timed out'),
            rss_no_better: t('RSS body kept')
        };
        return labels[status] || t('Unknown status');
    }

    function reason_label(reason) {
        var labels = {
            already_cached: t('Already cached'),
            quality_better: t('Saved'),
            embedded_shell: t('Embedded widget shell, not article text'),
            cache_missing: t('Saved full-text copy is unavailable'),
            batch_time_limit: t('Batch time limit reached'),
            story_missing: t('Story is gone'),
            not_authorized: t('No longer available'),
            feed_missing: t('Feed is gone'),
            route_unavailable: t('Network route unavailable'),
            blocked_url: t('Address is blocked'),
            consent_wall: t('Site requires consent'),
            access_blocked: t('Site refused access'),
            http_error: t('Fetch failed'),
            fetch_error: t('Fetch failed'),
            no_candidates: t('No usable full text'),
            banned_url: t('Address is blocked'),
            unsafe_url: t('Address is unsafe'),
            quality_not_better: t('Saved text is not better than RSS'),
            rss_better: t('RSS text is already better'),
            existing_better: t('Existing text is better'),
            empty: t('No usable full text'),
            stale_job: t('Job expired'),
            user_missing: t('Account is gone'),
            queue_unavailable: t('Could not queue the job'),
            batch_error: t('Batch failed'),
            http_permanent: t('Publisher refused the request'),
            network_error: t('Network error'),
            cache_invalid: t('Saved copy is invalid'),
            cache_unreadable: t('Saved copy could not be read'),
            cache_empty: t('Saved copy is empty'),
            cache_digest_mismatch: t('Saved copy does not match its fingerprint'),
            cache_too_large: t('Saved copy is too large')
        };
        if (!reason) return '';
        return labels[reason] || t('Unknown reason');
    }


    // R34: keep stored article HTML intact, but make every image responsive and
    // give images without alt text a harmless accessible fallback.
    function mark_image_failed($img) {
        $img.addClass('NB-image-failed').attr('aria-hidden', 'true');
        var $anchor = $img.closest('picture').length ? $img.closest('picture') : $img;
        if ($anchor.next('.NB-image-fallback').length) return;
        var $fallback = $('<span class="NB-image-fallback" role="status"></span>');
        $fallback.append($('<span></span>').text(t('Image could not be loaded')));
        var $retry = $('<button type="button" class="NB-image-retry"></button>').text(t('Retry image'));
        $retry.on('click', function (e) {
            e.preventDefault();
            e.stopPropagation();
            if ($img.data('nbRetried')) return;
            $img.data('nbRetried', true);
            $retry.prop('disabled', true).text(t('Retried'));
            var src = $img.attr('src') || $img[0].currentSrc;
            $img.removeClass('NB-image-failed').removeAttr('aria-hidden');
            if (!src) return;
            $img.attr('src', '');
            window.setTimeout(function () { $img.attr('src', src); }, 0);
        });
        $fallback.append($retry);
        $anchor.after($fallback);
        $img.off('load.NBFulltext').on('load.NBFulltext', function () {
            if (this.naturalWidth > 0) {
                $img.removeClass('NB-image-failed').removeAttr('aria-hidden');
                $fallback.remove();
            }
        });
    }

    function handle_image_error(element) {
        mark_image_failed($(element));
    }

    function normalize_article(root) {
        var $root = $(root);
        var $contents = $root.is('.NB-feed-story-content, .NB-story-content')
            ? $root
            : $root.find('.NB-feed-story-content, .NB-story-content');
        $contents.find('img').each(function () {
            var $img = $(this);
            if (!$img.attr('alt')) $img.attr('alt', t('Article image'));
            var wasComplete = this.complete;
            var hadWidth = this.naturalWidth;
            var wasLazy = this.loading === 'lazy';
            $img.attr('loading', $img.attr('loading') || 'lazy');
            $img.off('error.NBFulltext').on('error.NBFulltext', function () {
                mark_image_failed($(this));
            });
            $img.off('load.NBFulltext').on('load.NBFulltext', function () {
                if (this.naturalWidth > 0) {
                    $(this).removeClass('NB-image-failed').removeAttr('aria-hidden');
                    $(this).next('.NB-image-fallback').remove();
                }
            });
            // A lazy image that has not started is not a failure. An eager image
            // that already completed with no pixels failed before our handler bound.
            if (wasComplete && hadWidth === 0 && (!wasLazy || this.currentSrc)) {
                mark_image_failed($img);
            }
        });
    }

    function safe_http_url(url) {
        return /^https?:\/\//i.test(url || '') ? url : '';
    }

    function format_time(value) {
        if (!value) return '';
        var date = new Date(value);
        if (isNaN(date.getTime())) return String(value);
        return date.toLocaleString();
    }

    NEWSBLUR.FulltextSelection = {
        mode: false,
        selected: {},
        filter_unprepared: true,
        max: 10,

        ensure_bar: function () {
            var self = this;
            var $bar = $('#NB-fulltext-selection-bar');
            if ($bar.length) return $bar;
            $bar = $('<div id="NB-fulltext-selection-bar" class="NB-fulltext-selection-bar" role="region" hidden></div>');
            $bar.append($('<span class="NB-fulltext-selection-count" aria-live="polite"></span>'));
            $bar.append($('<button type="button" class="NB-fulltext-selection-filter" aria-pressed="true"></button>'));
            $bar.append($('<button type="button" class="NB-fulltext-selection-start"></button>').text(t('Prepare full text')));
            $bar.append($('<button type="button" class="NB-fulltext-selection-clear"></button>').text(t('Clear')));
            $bar.append($('<button type="button" class="NB-fulltext-selection-jobs"></button>').text(t('Jobs')));
            $bar.append($('<button type="button" class="NB-fulltext-selection-exit"></button>').text(t('Cancel')));
            $bar.on('click', '.NB-fulltext-selection-filter', function () { self.toggle_filter(); });
            $bar.on('click', '.NB-fulltext-selection-start', function () { self.start_selected(); });
            $bar.on('click', '.NB-fulltext-selection-clear', function () { self.clear(); });
            $bar.on('click', '.NB-fulltext-selection-jobs', function () { if (NEWSBLUR.FulltextJobs) NEWSBLUR.FulltextJobs.open(); });
            $bar.on('click', '.NB-fulltext-selection-exit', function () { self.exit(); });
            $('body').append($bar);
            return $bar;
        },

        enter: function () {
            this.mode = true;
            this.selected = {};
            this.filter_unprepared = true;
            $('body').addClass('NB-fulltext-selecting NB-fulltext-filter-unprepared');
            this.ensure_bar().prop('hidden', false);
            this.update_ui();
            this.sync_all();
            $('.NB-toolbar-fulltext-prepare').attr('aria-pressed', 'true');
        },

        exit: function () {
            this.mode = false;
            this.selected = {};
            $('body').removeClass('NB-fulltext-selecting NB-fulltext-filter-unprepared');
            $('#NB-fulltext-selection-bar').prop('hidden', true);
            $('.NB-toolbar-fulltext-prepare').attr('aria-pressed', 'false');
            this.sync_all();
        },

        count: function () {
            return Object.keys(this.selected).length;
        },

        has: function (hash) {
            return !!this.selected[hash];
        },

        toggle: function (hash, checked, $input) {
            if (!this.mode || !hash) return;
            if (checked) {
                if (this.count() >= this.max) {
                    if ($input) $input.prop('checked', false).data('fulltext-limit', true);
                    this.flash(t('Pick up to %(max)s stories.', { max: this.max }));
                    return;
                }
                this.selected[hash] = true;
            } else {
                delete this.selected[hash];
            }
            this.update_ui();
            this.sync_all();
        },

        clear: function () {
            this.selected = {};
            this.update_ui();
            this.sync_all();
        },

        flash: function (message) {
            var $bar = this.ensure_bar();
            var $count = $bar.find('.NB-fulltext-selection-count');
            $count.text(message);
            window.setTimeout(function () {
                if (NEWSBLUR.FulltextSelection.mode) NEWSBLUR.FulltextSelection.update_ui();
            }, 2500);
        },

        toggle_filter: function () {
            this.filter_unprepared = !this.filter_unprepared;
            $('body').toggleClass('NB-fulltext-filter-unprepared', this.filter_unprepared);
            this.update_ui();
        },

        update_ui: function () {
            var count = this.count();
            var $bar = this.ensure_bar();
            $bar.find('.NB-fulltext-selection-count').text(
                t('Selected %(count)s / %(max)s', { count: count, max: this.max })
            );
            var $filter = $bar.find('.NB-fulltext-selection-filter');
            $filter.text(this.filter_unprepared ? t('Only unprepared') : t('Show all'))
                .attr('aria-pressed', this.filter_unprepared ? 'true' : 'false');
            $bar.find('.NB-fulltext-selection-start').prop('disabled', count === 0);
        },

        sync_checkbox: function ($checkbox, story) {
            var hash = $checkbox.val();
            var cached = (story && story.get('cached_fulltext')) || {};
            if (cached.available && this.selected[hash]) {
                delete this.selected[hash];
                this.update_ui();
            }
            $checkbox.prop('checked', !!this.selected[hash]);
            $checkbox.prop('disabled', !!cached.available);
        },

        sync_view: function (view) {
            var $checkbox = view.$el.find('.NB-fulltext-select');
            if ($checkbox.length) this.sync_checkbox($checkbox, view.model);
        },

        sync_all: function () {
            var self = this;
            $('.NB-fulltext-select').each(function () {
                var $checkbox = $(this);
                var story = NEWSBLUR.assets && NEWSBLUR.assets.stories &&
                    NEWSBLUR.assets.stories.get_by_story_hash($checkbox.val());
                if (story) self.sync_checkbox($checkbox, story);
            });
        },

        selected_hashes: function () {
            return Object.keys(this.selected);
        },

        start_selected: function () {
            var self = this;
            var hashes = this.selected_hashes();
            if (!hashes.length) return;
            var $button = $('#NB-fulltext-selection-bar .NB-fulltext-selection-start');
            $button.prop('disabled', true);
            NEWSBLUR.FulltextJobs.start(hashes, {
                onStarted: function () {
                    $button.prop('disabled', false);
                    // Keep the filter and the list position. The job panel is
                    // modal; closing it must return to the same selection view.
                    self.selected = {};
                    self.update_ui();
                    self.sync_all();
                },
                onError: function (message) {
                    $button.prop('disabled', false);
                    self.flash(message || t('Could not start full-text preparation.'));
                }
            });
        }
    };

    NEWSBLUR.FulltextJobs = {
        job: null,
        job_id: null,
        timer: null,
        callbacks: {},
        last_signature: null,

        ensure_panel: function () {
            var self = this;
            var $overlay = $('#NB-fulltext-jobs-overlay');
            if ($overlay.length) return $overlay;
            $overlay = $('<div id="NB-fulltext-jobs-overlay" class="NB-fulltext-jobs-overlay" hidden></div>');
            var $dialog = $('<div class="NB-fulltext-jobs-dialog" role="dialog" aria-modal="true" aria-labelledby="NB-fulltext-jobs-title"></div>');
            var $head = $('<div class="NB-fulltext-jobs-head"></div>');
            $head.append($('<h2 id="NB-fulltext-jobs-title"></h2>').text(t('Full-text jobs')));
            $head.append($('<button type="button" class="NB-fulltext-jobs-close" aria-label="' + _.escape(t('Close')) + '"></button>').text('×'));
            $dialog.append($head);
            $dialog.append($('<div class="NB-fulltext-jobs-status" aria-live="polite"></div>'));
            $dialog.append($('<div class="NB-fulltext-jobs-list"></div>'));
            $dialog.append($('<div class="NB-fulltext-jobs-footer"></div>').append(
                $('<span class="NB-fulltext-jobs-note"></span>').text(t('Jobs are kept for 30 minutes. Closing this panel does not cancel the batch.'))
            ).append($('<button type="button" class="NB-fulltext-jobs-close-button"></button>').text(t('Close'))));
            $overlay.append($dialog);
            $overlay.on('click', function (e) {
                if (e.target === $overlay[0]) self.close();
            });
            $overlay.on('click', '.NB-fulltext-jobs-close, .NB-fulltext-jobs-close-button', function () {
                self.close();
            });
            $('body').append($overlay);
            $(document).on('keydown.NBFulltextJobs', function (e) {
                if (e.key === 'Escape' && $('#NB-fulltext-jobs-overlay').is(':visible')) self.close();
            });
            return $overlay;
        },

        open: function (job_id, job, callbacks) {
            this.callbacks = callbacks || {};
            this.stop_poll();
            this.ensure_panel().prop('hidden', false);
            if (job) {
                this.job_id = job.job_id || job_id;
                this.render(job);
                if (job.state === 'queued' || job.state === 'running') this.poll(this.job_id);
                return;
            }
            if (job_id) {
                this.job_id = job_id;
                this.render(null, t('Loading full-text job...'));
                this.poll(job_id);
                return;
            }
            this.restore();
        },

        restore: function () {
            var self = this;
            this.render(null, t('Loading the latest full-text job...'));
            $.ajax({
                url: NEWSBLUR.URLs['fulltext-prepare'],
                type: 'POST',
                data: JSON.stringify({ recent: true }),
                contentType: 'application/json',
                dataType: 'json'
            }).done(function (data) {
                if (data && data.code === 1 && data.job) {
                    self.job_id = data.job_id;
                    self.render(data.job);
                    if (data.job.state === 'queued' || data.job.state === 'running') self.poll(data.job_id);
                } else {
                    self.render(null, (data && data.message) || t('No full-text job yet.'));
                }
            }).fail(function () {
                self.render(null, t('Could not load the full-text job. Try again.'));
            });
        },

        start: function (hashes, callbacks, options) {
            var self = this;
            callbacks = callbacks || {};
            options = options || {};
            if (!hashes || !hashes.length) {
                if (callbacks.onError) callbacks.onError(t('Pick a few stories first.'));
                return;
            }
            var payload = { story_hashes: hashes };
            if (options.retry_of) payload.retry_of = options.retry_of;
            $.ajax({
                url: NEWSBLUR.URLs['fulltext-prepare'],
                type: 'POST',
                data: JSON.stringify(payload),
                contentType: 'application/json',
                dataType: 'json'
            }).done(function (data) {
                if (data && data.code === 1 && data.job) {
                    if (callbacks.onStarted) callbacks.onStarted(data.job);
                    self.open(data.job_id, data.job, callbacks);
                } else if (callbacks.onError) {
                    callbacks.onError((data && data.message) || t('Could not start full-text preparation.'));
                }
            }).fail(function () {
                if (callbacks.onError) callbacks.onError(t('Could not start full-text preparation.'));
            });
        },

        poll: function (job_id) {
            var self = this;
            this.stop_poll();
            $.ajax({
                url: NEWSBLUR.URLs['fulltext-prepare'],
                type: 'POST',
                data: JSON.stringify({ job_id: job_id }),
                contentType: 'application/json',
                dataType: 'json'
            }).done(function (data) {
                if (self.job_id !== job_id) return;
                if (!data || data.code !== 1 || !data.job) {
                    self.render(null, (data && data.message) || t('That full-text job expired.'));
                    return;
                }
                self.render(data.job);
                if (data.job.state === 'queued' || data.job.state === 'running') {
                    self.timer = window.setTimeout(function () { self.poll(job_id); }, 1200);
                }
            }).fail(function () {
                if (self.job_id !== job_id) return;
                var $status = $('#NB-fulltext-jobs-overlay .NB-fulltext-jobs-status');
                if ($status.length) $status.text(t('Connection lost. Reconnecting...'));
                self.timer = window.setTimeout(function () { self.poll(job_id); }, 2500);
            });
        },

        stop_poll: function () {
            if (this.timer) {
                window.clearTimeout(this.timer);
                this.timer = null;
            }
        },

        close: function () {
            this.stop_poll();
            $('#NB-fulltext-jobs-overlay').prop('hidden', true);
            if (this.callbacks.onClose) this.callbacks.onClose();
        },

        retryable: function (item) {
            if (!item || ['blocked', 'no_fulltext', 'timeout', 'not_attempted'].indexOf(item.status) === -1) return false;
            if (item.retry_class) return item.retry_class === 'retryable';
            var reason = item.reason || '';
            if (['quality_not_better', 'rss_better', 'existing_better', 'banned_url',
                 'unsafe_url', 'embedded_shell', 'not_authorized', 'feed_missing',
                 'route_unavailable', 'access_blocked', 'blocked_url', 'consent_wall',
                 'stale_job', 'http_permanent'].indexOf(reason) !== -1) {
                return false;
            }
            return true;
        },

        retry_items: function (items) {
            var self = this;
            var hashes = [];
            _.each(items || [], function (item) {
                if (self.retryable(item) && item.story_hash && hashes.indexOf(item.story_hash) === -1) {
                    hashes.push(item.story_hash);
                }
            });
            if (!hashes.length) return;
            if (!window.confirm(t('Retry %(count)s failed item(s)? Saved full text is kept.', { count: hashes.length }))) return;
            this.start(hashes, {
                onError: function (message) {
                    var $status = $('#NB-fulltext-jobs-overlay .NB-fulltext-jobs-status');
                    $status.text(message || gettext('Could not start full-text preparation.'));
                }
            }, { retry_of: this.job_id });
        },

        counts: function (job) {
            var counts = {
                saved: 0, existing_fulltext: 0, blocked: 0, no_fulltext: 0,
                not_attempted: 0, timeout: 0, queued: 0, running: 0,
                rss_no_better: 0, retryable: 0, permanent: 0, unknown: 0
            };
            _.each((job && job.items) || [], function (item) {
                if (counts[item.status] !== undefined) counts[item.status] += 1;
                // Status already counts saved/existing_fulltext. Only count the
                // outcome classes that are not statuses, or the panel reports
                // more completed items than the batch contains.
                if (['rss_no_better', 'retryable', 'permanent', 'unknown'].indexOf(item.retry_class) !== -1) {
                    counts[item.retry_class] += 1;
                }
            });
            return counts;
        },

        partition: function (job) {
            // One item belongs to exactly one visible outcome.  Status and
            // retry_class overlap by design (no_fulltext + rss_no_better, or
            // blocked + permanent), so the old additive count could report a
            // batch as more than its size.  This partition is what the summary
            // and the per-item badges use.
            var out = {
                saved: 0, existing_fulltext: 0, blocked: 0, no_fulltext: 0,
                not_attempted: 0, timeout: 0, queued: 0, running: 0,
                rss_no_better: 0, retryable: 0, unknown: 0
            };
            _.each((job && job.items) || [], function (item) {
                var status = item.status || 'unknown';
                var retry = item.retry_class || '';
                if (status === 'saved') out.saved += 1;
                else if (status === 'existing_fulltext') out.existing_fulltext += 1;
                else if (retry === 'rss_no_better') out.rss_no_better += 1;
                else if (retry === 'retryable') out.retryable += 1;
                else if (retry === 'unknown') out.unknown += 1;
                else if (status === 'blocked' || retry === 'permanent') out.blocked += 1;
                else if (status === 'no_fulltext') out.no_fulltext += 1;
                else if (out[status] !== undefined) out[status] += 1;
                else out.unknown += 1;
            });
            return out;
        },

        summary: function (job) {
            var counts = this.partition(job);
            var total = (job.items || []).length;
            var done = total - counts.queued - counts.running;
            var unresolved = counts.blocked + counts.retryable + counts.no_fulltext +
                counts.timeout + counts.unknown + counts.not_attempted;
            var parts = [];
            if ((job.state === 'done' || job.state === 'partial') && unresolved > 0) {
                parts.push(t('Partially completed %(done)s/%(total)s', { done: done, total: total }));
            } else if (job.state === 'done' || job.state === 'partial') {
                parts.push(t('Completed %(done)s/%(total)s', { done: done, total: total }));
            } else if (job.state === 'failed') {
                parts.push(t('Job failed %(done)s/%(total)s', { done: done, total: total }));
            } else {
                parts.push(t('Preparing full text %(done)s/%(total)s', { done: done, total: total }));
            }
            if (counts.saved) parts.push(t('New %(n)s', { n: counts.saved }));
            if (counts.existing_fulltext) parts.push(t('Already saved %(n)s', { n: counts.existing_fulltext }));
            if (counts.rss_no_better) parts.push(t('Kept RSS body %(n)s', { n: counts.rss_no_better }));
            if (counts.blocked) parts.push(t('Access limited or permanent %(n)s', { n: counts.blocked }));
            if (counts.no_fulltext) parts.push(t('No full text %(n)s', { n: counts.no_fulltext }));
            if (counts.retryable) parts.push(t('Retryable %(n)s', { n: counts.retryable }));
            if (counts.queued) parts.push(t('Queued %(n)s', { n: counts.queued }));
            if (counts.running) parts.push(t('Running %(n)s', { n: counts.running }));
            if (counts.not_attempted) parts.push(t('Not attempted %(n)s', { n: counts.not_attempted }));
            if (counts.timeout) parts.push(t('Timed out %(n)s', { n: counts.timeout }));
            if (counts.unknown) parts.push(t('Unclear outcome %(n)s', { n: counts.unknown }));
            if (job.error_code) parts.push(reason_label(job.error_code));
            return parts.join(' · ');
        },

        render: function (job, message) {
            var self = this;
            var $overlay = this.ensure_panel();
            var $status = $overlay.find('.NB-fulltext-jobs-status');
            var $list = $overlay.find('.NB-fulltext-jobs-list');
            $list.empty();
            if (!job) {
                $status.text(message || '');
                return;
            }
            this.job = job;
            this.job_id = job.job_id || this.job_id;
            $status.text(this.summary(job));
            var failed_items = _.filter(job.items || [], function (item) { return self.retryable(item); });
            if (failed_items.length) {
                var $retry_all = $('<button type="button" class="NB-fulltext-jobs-retry-all"></button>')
                    .text(t('Retry failed (%(count)s)', { count: failed_items.length }));
                $retry_all.on('click', function () { self.retry_items(failed_items); });
                $status.append(' ').append($retry_all);
            }
            _.each(job.items || [], function (item) {
                var $details = $('<details class="NB-fulltext-job-item"></details>');
                $details.addClass('NB-fulltext-job-' + (item.status || 'queued'));
                var $summary = $('<summary class="NB-fulltext-job-summary"></summary>');
                $summary.append($('<span class="NB-fulltext-job-title"></span>').text(item.title || t('Untitled')));
                var item_status = item.retry_class === 'rss_no_better' ? 'rss_no_better' : item.status;
                $details.addClass('NB-fulltext-job-' + item_status);
                $summary.append($('<span class="NB-fulltext-job-status"></span>').text(status_label(item_status)));
                $details.append($summary);
                var $body = $('<div class="NB-fulltext-job-detail"></div>');
                var feed = NEWSBLUR.assets && NEWSBLUR.assets.get_feed && NEWSBLUR.assets.get_feed(item.feed_id);
                var feed_title = item.feed_title || (feed && feed.get('feed_title')) || t('Feed');
                $body.append($('<div></div>').text(t('Source: %(source)s', { source: feed_title })));
                if (item.reason) $body.append($('<div></div>').text(t('Reason: %(reason)s', { reason: reason_label(item.reason) })));
                if (item.chars || item.paragraphs) {
                    $body.append($('<div></div>').text(t('Text: %(chars)s characters, %(paragraphs)s paragraphs', {
                        chars: item.chars || 0, paragraphs: item.paragraphs || 0
                    })));
                }
                if (item.images !== undefined) {
                    $body.append($('<div></div>').text(t('Image candidates: %(n)s (not decoded)', { n: item.images || 0 })));
                }
                if (item.updated_at) $body.append($('<div></div>').text(t('Updated: %(time)s', { time: format_time(item.updated_at) })));
                var $actions = $('<div class="NB-fulltext-job-actions"></div>');
                var $open = $('<button type="button" class="NB-fulltext-job-open"></button>').text(t('Open in reader'));
                $open.on('click', function () { self.open_item(item); });
                $actions.append($open);
                if (self.retryable(item)) {
                    var $retry = $('<button type="button" class="NB-fulltext-job-retry"></button>').text(t('Retry failed item'));
                    $retry.on('click', function () { self.retry_items([item]); });
                    $actions.append($retry);
                }
                var original = safe_http_url(item.permalink);
                if (original) {
                    $actions.append($('<a target="_blank" rel="noopener noreferrer"></a>').attr('href', original).text(t('Original article')));
                }
                $body.append($actions);
                $details.append($body);
                $list.append($details);
            });
            this.apply_job(job);
        },

        sync_story_state: function (story) {
            if (!story || !story.story_title_view) return;
            var state = story.fulltext_state();
            var $view = story.story_title_view.$el;
            $view.attr('data-fulltext-state', state.key);
            $view.find('.NB-story-title').attr('data-fulltext-state', state.key);
            var $badge = $view.find('.NB-story-fulltext-state').first();
            if (!$badge.length) return;
            $badge.attr('class', 'NB-story-fulltext-state NB-fulltext-state-' + state.key)
                .attr('title', state.title).attr('aria-label', state.label);
            $badge.empty().append($('<span class="NB-fulltext-state-dot" aria-hidden="true"></span>'))
                .append(document.createTextNode(state.label));
            if (NEWSBLUR.FulltextSelection) {
                NEWSBLUR.FulltextSelection.sync_view(story.story_title_view);
            }
        },

        apply_job: function (job) {
            var self = this;
            var signature = [];
            _.each((job && job.items) || [], function (item) {
                if (['queued', 'running'].indexOf(item.status) !== -1) return;
                signature.push(item.story_hash + ':' + item.status + ':' + (item.updated_at || ''));
                var story = NEWSBLUR.assets && NEWSBLUR.assets.stories &&
                    NEWSBLUR.assets.stories.get_by_story_hash(item.story_hash);
                if (!story) return;
                var current = story.get('cached_fulltext') || {};
                if (item.status === 'saved' || item.status === 'existing_fulltext') {
                    story.set('cached_fulltext', {
                        available: true,
                        status: item.meta_status || 'saved',
                        reason: item.meta_reason || item.reason || 'already_cached',
                        fetched_at: item.updated_at || current.fetched_at,
                        cache_revision: item.cache_revision || current.cache_revision || '',
                        content_sha256: item.content_sha256 || current.content_sha256 || '',
                        cache_valid: item.cache_valid !== false,
                        cache_verification: item.cache_verification || current.cache_verification || 'metadata_only',
                        refresh_failed: '',
                        refresh_failed_at: '',
                        quality: {
                            score: (current.quality || {}).score,
                            paragraphs: item.paragraphs || (current.quality || {}).paragraphs || 0,
                            chars: item.chars || (current.quality || {}).chars || 0
                        }
                    });
                } else if (item.status === 'blocked' || item.status === 'no_fulltext' ||
                           item.status === 'timeout') {
                    var authoritativeMissing = item.reconciled === 'cache_missing' ||
                        item.reason === 'cache_missing' || item.reason === 'cache_invalid' ||
                        item.reason === 'cache_digest_mismatch' || item.reason === 'cache_unreadable' ||
                        item.cache_valid === false || item.cache_verification === 'invalid';
                    if (current.available && !authoritativeMissing) {
                        // The article already has a reading copy. A later batch
                        // failure describes this refresh attempt, never the copy.
                        story.set('cached_fulltext', _.extend({}, current, {
                            available: true,
                            refresh_failed: item.meta_reason || item.reason || 'fetch_error',
                            refresh_failed_at: item.updated_at || current.fetched_at || ''
                        }));
                    } else {
                        story.set('cached_fulltext', {
                            available: false,
                            status: 'failed',
                            reason: item.meta_reason || item.reason || 'fetch_error',
                            fetched_at: current.fetched_at || '',
                            cache_revision: '',
                            content_sha256: '',
                            cache_valid: false,
                            quality: current.quality || {},
                            refresh_failed: item.meta_reason || item.reason || 'fetch_error',
                            refresh_failed_at: item.updated_at || ''
                        });
                        if (authoritativeMissing && story.story_view &&
                            story.story_view.show_rss_after_cache_loss) {
                            story.story_view.show_rss_after_cache_loss();
                        }
                        var grid = NEWSBLUR.app && NEWSBLUR.app.grid_reader;
                        if (authoritativeMissing && grid && grid.story === story &&
                            grid.show_rss_after_cache_loss) {
                            grid.show_rss_after_cache_loss();
                        }
                    }
                } else {
                    return;
                }
                self.sync_story_state(story);
                if (story.story_view) {
                    if (story.story_view.update_content_toolbar) story.story_view.update_content_toolbar();
                    if (story.get('selected') && story.story_view.maybe_show_cached_fulltext) {
                        story.story_view.maybe_show_cached_fulltext();
                    }
                }
            });
            var joined = signature.join('|');
            if (joined !== this.last_signature) {
                this.last_signature = joined;
                if (this.callbacks.onChange) this.callbacks.onChange(job);
            }
            if (NEWSBLUR.FulltextSelection) NEWSBLUR.FulltextSelection.sync_all();
        },

        normalize_article: normalize_article,
        handle_image_error: handle_image_error,

        open_item: function (item) {
            var story = NEWSBLUR.assets && NEWSBLUR.assets.stories &&
                NEWSBLUR.assets.stories.get_by_story_hash(item.story_hash);
            this.close();
            if (!story) {
                window.location = '/site/' + item.feed_id + '/?story=' + encodeURIComponent(item.story_hash);
                return;
            }
            var title_view = story.story_title_view;
            var is_grid = title_view && (
                title_view.options.is_grid || (title_view.$el && title_view.$el.find('.NB-grid-card').length)
            );
            if (is_grid && NEWSBLUR.app.grid_reader) {
                NEWSBLUR.app.grid_reader.open(story, title_view);
                if (NEWSBLUR.app.grid_reader.show_cached_fulltext) {
                    NEWSBLUR.app.grid_reader.show_cached_fulltext();
                }
                return;
            }
            if (NEWSBLUR.reader.active_feed != item.feed_id) {
                NEWSBLUR.reader.open_feed(item.feed_id, { story_id: item.story_hash });
            } else {
                NEWSBLUR.reader.select_story_in_feed({ story_id: item.story_hash });
            }
            var layout = NEWSBLUR.assets.view_setting(item.feed_id, 'layout');
            if (layout === 'split' || layout === 'full') {
                window.setTimeout(function () {
                    if (NEWSBLUR.reader.story_view !== 'text') {
                        NEWSBLUR.reader.switch_taskbar_view('text');
                    }
                }, 250);
            }
            var attempts = 0;
            var reveal_saved = function () {
                var detail = story.story_title_view && story.story_title_view.story_detail;
                var story_hash = story.get('story_hash');
                var text_tab = NEWSBLUR.app && NEWSBLUR.app.text_tab_view;
                if (!detail && text_tab && text_tab.story === story) detail = text_tab.story_detail;
                if (!detail) {
                    if (attempts++ < 40) window.setTimeout(reveal_saved, 150);
                    return;
                }
                var render = function () {
                    if (detail.render_cached_fulltext) detail.render_cached_fulltext();
                };
                if (story.get('original_text')) {
                    render();
                    return;
                }
                if (detail.set_content_status) detail.set_content_status(gettext('Loading saved full text…'));
                var request_id = detail._cached_fulltext_request_id = (detail._cached_fulltext_request_id || 0) + 1;
                var current = function () {
                    return detail &&
                        !detail._is_destroyed &&
                        detail._cached_fulltext_request_id === request_id &&
                        detail.model &&
                        detail.model.get('story_hash') === story_hash &&
                        document.documentElement.contains(detail.el);
                };
                NEWSBLUR.assets.fetch_original_text(story_hash, function (data, outcome) {
                    if (!current()) return;
                    if (outcome && outcome.model_missing) {
                        if (detail.set_content_status) detail.set_content_status(gettext('This story is no longer available.'));
                        return;
                    }
                    if (!outcome || !outcome.accepted || !outcome.current_story || outcome.current_story !== detail.model) return;
                    if (data && data.original_text) {
                        render();
                        return;
                    }
                    if (detail.set_content_status) detail.set_content_status(gettext('No saved full text could be read. Showing the RSS content.'));
                }, function (xhr, status, error, outcome) {
                    if (!current()) return;
                    if (outcome && outcome.model_missing) {
                        if (detail.set_content_status) detail.set_content_status(gettext('This story is no longer available.'));
                        return;
                    }
                    if (detail.set_content_status) detail.set_content_status(gettext('Could not read the saved full text. Showing the RSS content.'));
                }, { cached_only: true });
            };
            window.setTimeout(reveal_saved, 150);
        }
    };

    $(document).on('error', '.NB-feed-story-content img, .NB-story-content img', function () {
        if (NEWSBLUR.FulltextJobs && NEWSBLUR.FulltextJobs.handle_image_error) {
            NEWSBLUR.FulltextJobs.handle_image_error(this);
        } else {
            $(this).addClass('NB-image-failed');
        }
    });

    $(document).on('click', '.NB-toolbar-fulltext-prepare', function (e) {
        e.preventDefault();
        e.stopPropagation();
        if (!NEWSBLUR.FulltextSelection) return;
        if (NEWSBLUR.FulltextSelection.mode) NEWSBLUR.FulltextSelection.exit();
        else NEWSBLUR.FulltextSelection.enter();
    });

    $(document).on('click', '.NB-toolbar-fulltext-jobs', function (e) {
        e.preventDefault();
        e.stopPropagation();
        if (NEWSBLUR.FulltextJobs) NEWSBLUR.FulltextJobs.open();
    });
})();
