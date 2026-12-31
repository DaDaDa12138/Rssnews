NEWSBLUR.Models.Story = Backbone.Model.extend({

    initialize: function () {
        this.bind('change:starred', this.change_starred);
        this.bind('change:user_tags', this.change_user_tags);
        this.bind('change:selected', this.select_story);
        this.bind('change:highlights', this.update_highlights);
        this.bind('change:user_notes', this.update_notes);
        this.story_permalink = this.get('story_permalink');
        this.story_title = this.get('story_title');
    },

    select_story: function (story, selected) {
        // console.log(['select_story', this, this.collection, story, selected]);
        if (this.collection) this.collection.detect_selected_story(this, selected);
    },

    feed: function () {
        return NEWSBLUR.assets.get_feed(this.get('story_feed_id'));
    },

    score: function () {
        if (NEWSBLUR.reader.flags['starred_view']) {
            return 2;
        } else {
            return NEWSBLUR.utils.compute_story_score(this);
        }
    },

    score_name: function (score) {
        score = !_.isUndefined(score) ? score : this.score();
        var score_name = 'neutral';
        if (score > 0) score_name = 'positive';
        if (score < 0) score_name = 'negative';
        return score_name;
    },

    content_preview: function (attribute, length, preserve_paragraphs) {
        var content = this.get(attribute);
        if (!attribute || !content) content = this.story_content();
        // First do a naive strip, which is faster than rendering which makes network calls
        content = content && content
            .replace(/<p(>| [^>]+>)/ig, '\n\n')
            .replace(/(<br(\s*\/)?>\s*){3,}/igm, '\n\n')
            .replace(/<(\/)?h[1-6].*?>/igm, '\n\n')
            .replace(/<(div).*?>/igm, '\n\n')
            .replace(/<blockquote.*?>/igm, '\n\n&gt; ')
            .replace(/<[^>]+>/ig, ' ')
            .replace(/&nbsp;/ig, ' ')
            .replace(/[\u00a0\u200c]/g, ' ') // Invisible space, boo
            .replace(/(\n\s*\n){1,}/gm, '\n\n')
            .replace(/\n\n&gt;\s+/gm, '\n\n&gt; ')
            .replace(/([^\n])\n([^\n])/gm, '$1 $2');

        if (!preserve_paragraphs) {
            content = content && content.replace(/\s+/gm, ' ');
        }

        content = _.string.prune(_.string.trim(content), length || 150, "...");
        if (preserve_paragraphs) {
            content = content.replace(/\n/gm, '<br>')
        }
        return content
    },

    safe_permalink: function () {
        var url = this.get('story_permalink');
        return this._safe_http_url(url);
    },

    _safe_http_url: function (url) {
        if (!url || !/^https?:\/\//i.test(url)) return '#';
        return url;
    },

    feed_route: function () {
        var route = this.get('feed_route');
        if (route && route.mode) return route;
        var feed = this.feed();
        return (feed && feed.get && feed.get('network_route')) || null;
    },

    image_route_mode: function () {
        var route = this.feed_route();
        return (route && route.mode) || '';
    },

    image_url: function (index) {
        if (!index) index = 0;
        if (this.get('image_urls') && this.get('image_urls').length >= index + 1) {
            var url = this.get('image_urls')[index];
            if (!url || !/^(https?:\/\/|data:image\/)/i.test(url)) return undefined;
            var route_mode = this.image_route_mode();
            if (route_mode == 'unavailable') {
                // Fail closed: no publisher request while the feed's route is broken.
                return /^data:image\//i.test(url) ? url : undefined;
            }
            if (route_mode == 'proxy' && NEWSBLUR.image_proxy_url &&
                /^https?:\/\//i.test(url)) {
                // Proxy-required feeds go straight to the validated proxy; never
                // swap in a signed direct URL first.
                return NEWSBLUR.image_proxy_url(url, this.get('story_hash'));
            }
            if (window.location.protocol == 'https:' &&
                _.str.startsWith(url, "http://")) {
                var secure_urls = this.get('secure_image_urls');
                var secure_url = secure_urls && secure_urls[url];
                if (secure_url) url = secure_url;
            }
            return url;
        }
    },

    story_content: function () {
        return this.secure_content('story_content');
    },

    original_text: function () {
        return this.secure_content('original_text');
    },

    secure_content: function (content_attr) {
        var content = this.get(content_attr);
        if (!content) return content;

        var route_mode = this.image_route_mode();
        if (route_mode == 'proxy' || route_mode == 'unavailable') {
            // Rewrite the publisher's original URLs BEFORE the signed-URL swap:
            // a proxy-required feed must not turn http:// images into a direct
            // same-origin signed URL that skips the selected route.
            if (NEWSBLUR.image_rewrite_html) {
                content = NEWSBLUR.image_rewrite_html(content, {
                    story_hash: this.get('story_hash'),
                    route: route_mode
                });
            }
            return content;
        }

        if (window.location.protocol == 'https:') {
            _.each(this.get('secure_image_urls'), function (secure_url, url) {
                if (_.str.startsWith(url, "http://")) {
                    // console.log(['Securing image url', url, secure_url]);
                    content = content.split(url).join(secure_url);
                }
            });
        }

        return content;
    },

    story_authors: function () {
        let authors = this.get('story_authors') || "";
        return authors.replace(/</g, '&lt;').replace(/>/g, '&gt;');
    },

    // Full-text state is server metadata from the cached copy, never inferred
    // from the RSS body length. A failed fetch stays failed until a new attempt
    // replaces the metadata; a saved copy always wins over an older failure.
    fulltext_state: function () {
        var cached = this.get('cached_fulltext') || {};
        var failed_reasons = {
            banned_url: true, consent_wall: true, access_blocked: true,
            http_error: true, fetch_error: true, route_unavailable: true,
            no_candidates: true, unsafe_url: true, no_fulltext: true
        };
        var better_reasons = {
            quality_not_better: true, rss_better: true, existing_better: true
        };
        if (cached.available) {
            return {
                key: 'saved',
                label: gettext('Saved full text'),
                title: cached.refresh_failed ?
                    gettext('A full-text copy is saved; the last refresh failed. The saved copy is unchanged.') :
                    gettext('A full-text copy is saved for this story')
            };
        }
        if (better_reasons[cached.reason]) {
            return {
                key: 'summary',
                label: gettext('RSS content'),
                title: gettext('The RSS content is already the better reading copy')
            };
        }
        if (cached.status === 'failed' || failed_reasons[cached.reason]) {
            return {
                key: 'failed',
                label: gettext('Full text failed'),
                title: gettext('The last full-text fetch did not succeed')
            };
        }
        return {
            key: 'summary',
            label: gettext('RSS summary only'),
            title: gettext('Full text has not been prepared')
        };
    },

    user_highlights: function () {
        var highlights = this.get('highlights');
        return highlights;
    },

    // stories.js keeps NewsBlur's English date style; other languages use the browser's Intl formats.
    localized_date_parts: function (date) {
        // Latin digits match the server's dates and Inflector.commas counts.
        var language = document.documentElement.lang + '-u-nu-latn';
        // The locale's own clock convention applies unless the reader chose 24-hour time.
        var hour12 = NEWSBLUR.assets.preference('dateformat') == "24" ? false : undefined;
        return {
            time: date.toLocaleTimeString(language, { hour: 'numeric', minute: '2-digit', hour12: hour12 }),
            short_date: date.toLocaleDateString(language, { day: 'numeric', month: 'short', year: 'numeric' }),
            date: date.toLocaleDateString(language, { day: 'numeric', month: 'long', year: 'numeric' }),
            weekday: date.toLocaleDateString(language, { weekday: 'long' })
        };
    },

    formatted_short_date: function () {
        var timestamp = this.get('story_timestamp');
        var dateformat = NEWSBLUR.assets.preference('dateformat');
        var date = new Date(parseInt(timestamp, 10) * 1000);
        var midnight_today = function () {
            var midnight = new Date();
            midnight.setHours(0);
            midnight.setMinutes(0);
            midnight.setSeconds(0);
            return midnight;
        };
        var midnight_tomorrow = function (midnight, days) {
            if (!days) days = 1;
            return new Date(midnight.getTime() + days * 60 * 60 * 24 * 1000);
        };
        var midnight_yesterday = function (midnight) {
            return midnight_tomorrow(midnight, -1);
        };
        var midnight = midnight_today();
        // Both locales go through Intl. The English branch used to call moment's
        // date.format() on a plain Date, which throws as soon as the interface is
        // English and leaves the story list half-rendered.
        var parts = this.localized_date_parts(date);
        if (date > midnight_tomorrow(midnight) && date < midnight_tomorrow(midnight, 2)) {
            return interpolate(gettext("Tomorrow, %(time)s"), parts, true);
        } else if (date > midnight && date <= midnight_tomorrow(midnight)) {
            return parts.time;
        } else if (date > midnight_yesterday(midnight) && date <= midnight) {
            return interpolate(gettext("Yesterday, %(time)s"), parts, true);
        }
        return interpolate(gettext("%(date)s, %(time)s"), { date: parts.short_date, time: parts.time }, true);
    },

    // stories.js: Grid cards show a relative age ("3 hours ago") so a card row
    // stays readable without the absolute date. Anything older than a week, in
    // the future, or on a browser without Intl.RelativeTimeFormat falls back to
    // the existing absolute short date.
    formatted_relative_date: function () {
        var timestamp = parseInt(this.get('story_timestamp'), 10);
        if (!timestamp) return this.formatted_short_date();
        var seconds = Math.round((Date.now() - timestamp * 1000) / 1000);
        if (seconds < 0 || seconds > 7 * 24 * 60 * 60) return this.formatted_short_date();
        var language = document.documentElement.lang || 'en';
        var units = [['day', 86400], ['hour', 3600], ['minute', 60], ['second', 1]];
        try {
            var formatter = new Intl.RelativeTimeFormat(language, { numeric: 'auto' });
            for (var i = 0; i < units.length; i++) {
                var amount = Math.floor(seconds / units[i][1]);
                if (amount >= 1 || units[i][0] === 'second') {
                    return formatter.format(-amount, units[i][0]);
                }
            }
        } catch (error) {
            // Intl.RelativeTimeFormat is unavailable or the locale is unsupported.
        }
        return this.formatted_short_date();
    },

    formatted_long_date: function () {
        var timestamp = this.get('story_timestamp');
        var dateformat = NEWSBLUR.assets.preference('dateformat');
        var date = new Date(parseInt(timestamp, 10) * 1000);
        var midnight_today = function () {
            var midnight = new Date();
            midnight.setHours(0);
            midnight.setMinutes(0);
            midnight.setSeconds(0);
            return midnight;
        };
        var midnight_tomorrow = function (midnight, days) {
            if (!days) days = 1;
            return new Date(midnight.getTime() + days * 60 * 60 * 24 * 1000);
        };
        var midnight_yesterday = function (midnight) {
            return midnight_tomorrow(midnight, -1);
        };
        var beginning_of_month = function () {
            var month = new Date();
            month.setHours(0);
            month.setMinutes(0);
            month.setSeconds(0);
            month.setDate(1);
            return month;
        };
        var midnight = midnight_today();
        var parts = this.localized_date_parts(date);
        if (date > midnight_tomorrow(midnight) && date < midnight_tomorrow(midnight, 2)) {
            return interpolate(gettext("Tomorrow, %(date)s %(time)s"), parts, true);
        } else if (date > midnight && date <= midnight_tomorrow(midnight)) {
            return interpolate(gettext("Today, %(date)s %(time)s"), parts, true);
        } else if (date > midnight_yesterday(midnight) && date <= midnight) {
            return interpolate(gettext("Yesterday, %(date)s %(time)s"), parts, true);
        }
        return interpolate(gettext("%(weekday)s, %(date)s %(time)s"), parts, true);
    },

    mark_read: function (options) {
        return NEWSBLUR.assets.stories.mark_read(this, options);
    },

    open_story_in_new_tab: function (background) {
        this.mark_read({ skip_delay: true });

        // Safari browser on Linux is an impossibility, and thus we're actually
        // on a WebKit-based browser (WebKitGTK or QTWebKit). These can't handle
        // background tabs. Work around it by disabling backgrounding if we
        // think we're on Safari and we're also on X11 or Linux
        if ($.browser.safari && (/(\(X11|Linux)/.test(navigator.userAgent))) {
            background = false;
        }

        if (background && $.browser.webkit) {
            var event = new CustomEvent("openInNewTab", {
                bubbles: true,
                detail: { background: background }
            });
            var success = !this.story_title_view.$st.find('a')[0].dispatchEvent(event);
            if (!success) {
                success = this.story_title_view.$st.hasClass('NB-story-webkit-opened');
            }
            if (success) {
                // console.log(['Used safari extension to open link in background', success]);
                return;
            } else {
                // console.log(['Safari extension failed to open link in background', success, this.story_title_view.$st.find('a')[0]]);
            }
        }

        window.open(this.get('story_permalink'), '_blank');
        if (!background) {
            window.focus();
        }
    },

    // =================
    // = Saved Stories =
    // =================

    toggle_starred: function (force_starred) {
        this.set('user_tags', this.existing_tags(), { silent: true });

        if (!this.get('starred')) {
            NEWSBLUR.assets.starred_count += 1;
            this.set('starred', true);
        } else {
            NEWSBLUR.assets.starred_count -= 1;
            this.set('starred', false);
        }
        NEWSBLUR.reader.update_starred_count();
    },

    update_highlights: function () {
        console.log(['update_highlights', this.get('highlights')]);
        if (!this.get('starred')) {
            NEWSBLUR.assets.starred_count += 1;
            this.set('starred', true);
        } else {
            NEWSBLUR.assets.mark_story_as_starred(this.id);
        }
        NEWSBLUR.reader.update_starred_count();
    },

    update_notes: function () {
        NEWSBLUR.assets.mark_story_as_starred(this.id);
    },

    change_starred: function () {
        if (this.get('starred')) {
            NEWSBLUR.assets.mark_story_as_starred(this.id);
        } else {
            NEWSBLUR.assets.mark_story_as_unstarred(this.id);
        }
    },

    change_user_tags: function (tags, options, etc) {
        NEWSBLUR.assets.mark_story_as_starred(this.id);
    },

    existing_tags: function () {
        var tags = this.get('user_tags');

        if (!tags) {
            tags = this.folder_tags();
        }

        return tags || [];
    },

    unused_story_tags: function () {
        var tags = _.reduce(this.get('user_tags') || [], function (m, t) {
            return _.without(m, t);
        }, this.get('story_tags'));
        return tags;
    },

    folder_tags: function () {
        var folder_tags = [];
        var feed_id = this.get('story_feed_id');
        var feed = NEWSBLUR.assets.get_feed(feed_id);
        if (feed) {
            folder_tags = feed.parent_folder_names();
        }
        return folder_tags;
    },

    all_tags: function () {
        var tags = [];
        var story_tags = this.get('story_tags') || [];
        var user_tags = this.get('user_tags') || [];
        var folder_tags = this.folder_tags();
        var existing_tags = NEWSBLUR.assets.starred_feeds.all_tags();
        var all_tags = _.unique(_.compact(_.reduce([
            story_tags, user_tags, folder_tags, existing_tags
        ], function (x, m) {
            return m.concat(x);
        }, [])));

        return all_tags;
    }

});

NEWSBLUR.Collections.Stories = Backbone.Collection.extend({

    model: NEWSBLUR.Models.Story,

    read_stories: [],

    previous_stories_stack: [],

    active_story: null,

    page_fill_outs: 0,

    no_more_stories: false,

    initialize: function () {
        // this.bind('change:selected', this.detect_selected_story, this); // Handled in the Story model so it fires first
        this.bind('reset', this.clear_previous_stories_stack, this);
        // this.bind('change:selected', this.change_selected);
    },

    // ===========
    // = Actions =
    // ===========

    deselect_other_stories: function (selected_story) {
        // A batch or a phone/desktop layout switch can leave more than one
        // story selected. Clear every other selection; returning after the
        // first one made show_only_selected_story pick an arbitrary row.
        this.each(function (story) {
            if (story.get('selected') && story.id != selected_story.id) {
                story.set('selected', false);
            }
        });
    },

    mark_read: function (story, options) {
        options = options || {};
        var previously_read = story.get('read_status');
        var delay = NEWSBLUR.assets.preference('read_story_delay');
        if (options.skip_delay) {
            delay = 0;
        } else if (options.force) {
            delay = 0;
        } else if (delay == -1 || delay == -2) {
            return;
        }

        clearTimeout(this.read_story_delay);

        var _mark_read = _.bind(function () {
            if (!delay || (delay && this.active_story.id == story.id)) {
                var feed = NEWSBLUR.assets.get_feed(NEWSBLUR.reader.active_feed);
                if (!feed) {
                    feed = NEWSBLUR.assets.get_feed(story.get('story_feed_id'));
                }
                NEWSBLUR.assets.mark_story_hash_as_read(story, null, _.bind(function () {
                    this.store_failed_marked_read_story(story);
                }, this));

                this.update_read_count(story, { previously_read: previously_read });
            }
        }, this);

        if (delay) {
            this.read_story_delay = _.delay(_mark_read, delay * 1000);
        } else {
            _mark_read();
        }
    },

    mark_unread: function (story, options) {
        options = options || {};

        NEWSBLUR.assets.mark_story_as_unread(story.id, story.get('story_feed_id'), _.bind(function (read) {
            this.update_read_count(story, { unread: true });
            NEWSBLUR.assets.get_feed(story.get('story_feed_id')).force_update_counts();
        }, this), _.bind(function (data) {
            story.set('read_status', 1, { 'error_marking_unread': true, 'message': data.message });
            this.update_read_count(story, { unread: false });
            NEWSBLUR.assets.get_feed(story.get('story_feed_id')).force_update_counts();
        }, this));
        story.set('read_status', 0);
    },

    update_read_count: function (story, options) {
        options = options || {};

        if (options.previously_read) return;

        var active_feed = NEWSBLUR.assets.get_feed(NEWSBLUR.reader.active_feed);
        var story_feed = NEWSBLUR.assets.get_feed(story.get('story_feed_id'));

        if (!active_feed) {
            // River of News does not have an active feed.
            active_feed = story_feed;
        }

        if (story.score() > 0) {
            var active_count = active_feed && Math.max(active_feed.get('ps') + (options.unread ? 1 : -1), 0);
            var story_count = story_feed && Math.max(story_feed.get('ps') + (options.unread ? 1 : -1), 0);
            if (active_feed) active_feed.set('ps', active_count, { instant: true });
            if (story_feed) story_feed.set('ps', story_count, { instant: true });
        } else if (story.score() == 0) {
            var active_count = active_feed && Math.max(active_feed.get('nt') + (options.unread ? 1 : -1), 0);
            var story_count = story_feed && Math.max(story_feed.get('nt') + (options.unread ? 1 : -1), 0);
            if (active_feed) active_feed.set('nt', active_count, { instant: true });
            if (story_feed) story_feed.set('nt', story_count, { instant: true });
        } else if (story.score() < 0) {
            var active_count = active_feed && Math.max(active_feed.get('ng') + (options.unread ? 1 : -1), 0);
            var story_count = story_feed && Math.max(story_feed.get('ng') + (options.unread ? 1 : -1), 0);
            if (active_feed) active_feed.set('ng', active_count, { instant: true });
            if (story_feed) story_feed.set('ng', story_count, { instant: true });
        }

        // if ((unread_view == 'positive' && feed.get('ps') == 0) ||
        //     (unread_view == 'neutral' && feed.get('ps') == 0 && feed.get('nt') == 0) ||
        //     (unread_view == 'negative' && feed.get('ps') == 0 && feed.get('nt') == 0 && feed.get('ng') == 0)) {
        //     story_unread_counter.fall();
        // }
    },

    store_failed_marked_read_story: function (story) {
        console.log(['Failed to mark story as read, storing for later', story, story.get('story_hash')]);

        var failed_stories = JSON.parse(localStorage.getItem("NB:failed_marked_read_stories")) || [];

        if (!_.contains(failed_stories, story.get('story_hash'))) {
            failed_stories.push(story.get('story_hash'));
        }

        localStorage.setItem("NB:failed_marked_read_stories", JSON.stringify(failed_stories));
    },

    retry_failed_marked_read_stories: function (failed_stories) {
        if (!failed_stories) {
            failed_stories = JSON.parse(localStorage.getItem("NB:failed_marked_read_stories")) || [];
        }
        if (failed_stories.length == 0) return;

        var failed_story = _.first(failed_stories);
        console.log(['Retrying failed marked read stories', failed_stories, failed_story]);
        var story = new NEWSBLUR.Models.Story({ 'story_hash': failed_story, read_status: 0 });

        NEWSBLUR.assets.mark_story_hash_as_read(story, _.bind(function (read) {
            localStorage.setItem("NB:failed_marked_read_stories",
                JSON.stringify(_.without(failed_stories, failed_story)));
            this.retry_failed_marked_read_stories();
        }, this), _.bind(function () {
            this.store_failed_marked_read_story(story);
        }, this), { retrying_failed: true });

        this.update_read_count(story, { previously_read: story.get('read_status') });
    },

    clear_previous_stories_stack: function () {
        this.previous_stories_stack = [];
        this.active_story = null;
    },

    select_previous_story: function () {
        if (this.previous_stories_stack.length) {
            var previous_story = this.previous_stories_stack.pop();
            if (previous_story.get('selected') ||
                previous_story.score() < NEWSBLUR.reader.get_unread_view_score()) {
                this.select_previous_story();
                return;
            }

            previous_story.set('selected', true);
        }
    },

    // ==================
    // = Model Managers =
    // ==================

    visible: function (score) {
        score = _.isUndefined(score) ? NEWSBLUR.reader.get_unread_view_score() : score;

        return this.select(function (story) {
            return story.score() >= score || story.get('visible');
        });
    },

    last_visible: function (score) {
        score = _.isUndefined(score) ? NEWSBLUR.reader.get_unread_view_score() : score;
        var size = this.size();
        if (!size || size <= 0) return;

        for (var i = size - 1; i >= 0; i--) {
            var story = this.at(i);
            if (story.score() >= score || story.get('visible')) {
                return story;
            }
        }
    },

    visible_and_unread: function (score, include_active_story) {
        var active_story_id = this.active_story && this.active_story.id;
        score = _.isUndefined(score) ? NEWSBLUR.reader.get_unread_view_score() : score;

        return this.select(function (story) {
            var visible = story.score() >= score || story.get('visible');
            var same_story = include_active_story && story.id == active_story_id;
            var read = !!story.get('read_status');

            return visible && (!read || same_story);
        });
    },

    hidden: function (score) {
        score = _.isUndefined(score) ? NEWSBLUR.reader.get_unread_view_score() : score;

        return this.select(function (story) {
            return story.score() < score && !story.get('visible');
        });
    },

    limit: function (count) {
        this.models = this.models.slice(0, count);
    },

    limit_visible_on_dashboard: function (count) {
        // stories.js: a missing dashboard_count view setting yields NaN, which
        // used to pop every model and leave the dashboard river empty.
        if (isNaN(count) || count <= 0) count = 5;
        // var score = NEWSBLUR.reader.get_unread_view_score();

        while (this.models.length) {
            if (this.models.length <= count) return;
            var visible = this.visible();
            if (visible.length <= count) return;

            this.models.pop();
        }
    },

    // ===========
    // = Getters =
    // ===========

    get_next_story: function (direction, options) {
        options = options || {};
        if (direction == -1) return this.get_previous_story(options);

        var visible_stories = this.visible(options.score);
        console.log(['get_next_story', this.active_story, this == NEWSBLUR.assets.stories ? "stories" : "dashboard"]);
        if (!this.active_story) {
            return visible_stories[0];
        }

        var current_index = _.indexOf(visible_stories, this.active_story);

        if (current_index + 1 <= visible_stories.length) {
            return visible_stories[current_index + 1];
        }
    },

    get_previous_story: function (options) {
        options = options || {};
        var visible_stories = this.visible(options.score);

        if (!this.active_story) {
            return visible_stories[0];
        }

        var current_index = _.indexOf(visible_stories, this.active_story);

        if (current_index - 1 >= 0) {
            return visible_stories[current_index - 1];
        }
    },

    get_next_unread_story: function (options) {
        options = options || {};
        var visible_stories = this.visible_and_unread(options.score, true);
        if (!visible_stories.length) return;

        if (!this.active_story) {
            return visible_stories[0];
        }

        var current_index = _.indexOf(visible_stories, this.active_story);

        // The +1+1 is because the currently selected story is included, so it
        // counts for more than what is available.
        if (current_index + 1 + 1 <= visible_stories.length) {
            if (visible_stories[current_index + 1])
                return visible_stories[current_index + 1];
        } else if (current_index - 1 >= 0) {
            return visible_stories[current_index - 1];
        } else if (visible_stories.length == 1 && visible_stories[0] == this.active_story && !this.active_story.get('read_status')) {
            // If the current story is unread yet selected, switch it back.
            visible_stories[current_index].set('selected', false);
            return visible_stories[current_index];
        }
    },

    get_last_unread_story: function (unread_count, options) {
        options = options || {};
        var visible_stories = this.visible_and_unread(options.score);
        if (!visible_stories.length || visible_stories.length < unread_count) return;

        return _.last(visible_stories);
    },

    get_by_story_hash: function (story_hash) {
        return this.detect(function (s) { return s.get('story_hash') == story_hash; });
    },

    deselect: function () {
        this.each(function (story) {
            if (story.get('selected')) {
                story.set('selected', false);
            }
        });
    },

    // ==========
    // = Events =
    // ==========

    detect_selected_story: function (selected_story, selected) {
        if (selected) {
            // console.log(['detect_selected_story', selected, selected_story, this.active_story, this == NEWSBLUR.assets.stories ? "stories" : "dashboard"]);

            this.deselect_other_stories(selected_story);
            this.active_story = selected_story;
            NEWSBLUR.reader.active_story = selected_story;
            this.previous_stories_stack.push(selected_story);

            if (!selected_story.get('read_status') && !this.suppress_selection_mark_read) {
                this.mark_read(selected_story);
            }
        } else {
            clearTimeout(this.read_story_delay);
        }
    }

});
