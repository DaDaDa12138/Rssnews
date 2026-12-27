// ======================================
// = The icon rail (media/js/newsblur/views/rail_view.js) =
// ======================================

// The rail is the primary navigation: dashboard, all stories, saved stories and
// add site, plus theme / preferences / account at the bottom. Search lives in the
// story toolbar, which is visible at every breakpoint, so it is not repeated here.
// Badges read the same collections the sidebar uses, so they never drift.
NEWSBLUR.Views.Rail = Backbone.View.extend({

    el: '#NB-rail',

    events: {
        'click .NB-rail-item': 'handle_item_click',
        'click .NB-rail-collapse': 'toggle_collapsed'
    },

    STORAGE_KEY: 'nb-rail-collapsed',

    initialize: function () {
        this.listenTo(NEWSBLUR.assets.folders, 'reset change add remove', this.update_counts);
        this.listenTo(NEWSBLUR.assets.feeds, 'reset change add remove', this.update_counts);
        this.listenTo(NEWSBLUR.assets.stories, 'change:read_status', this.update_counts);
        this.update_counts();
        this.restore_collapsed();
        this.track_navigation();
    },

    restore_collapsed: function () {
        var collapsed = false;
        try {
            collapsed = window.localStorage.getItem(this.STORAGE_KEY) === '1';
        } catch (e) {}
        this.set_collapsed(collapsed);
    },

    toggle_collapsed: function (e) {
        e.preventDefault();
        e.stopPropagation();
        this.set_collapsed(!$('body').hasClass('NB-rail-collapsed'));
    },

    set_collapsed: function (collapsed) {
        $('body').toggleClass('NB-rail-collapsed', collapsed);
        this.$('.NB-rail-collapse')
            .attr('aria-expanded', collapsed ? 'false' : 'true')
            .attr('title', collapsed ? gettext('Expand navigation') : gettext('Collapse navigation'))
            .attr('aria-label', collapsed ? gettext('Expand navigation') : gettext('Collapse navigation'));
        try {
            window.localStorage.setItem(this.STORAGE_KEY, collapsed ? '1' : '0');
        } catch (e) {}
        if (NEWSBLUR.reader && NEWSBLUR.reader.resize) {
            NEWSBLUR.reader.resize();
        }
    },

    // The rail has to follow every route, not just its own clicks: opening a
    // feed from the sidebar, following a link or pressing back all move the
    // reader without going through handle_item_click. Wrapping pushState keeps
    // this in one place instead of patching every reader entry point.
    track_navigation: function () {
        var self = this;

        if (NEWSBLUR.router) {
            this.listenTo(NEWSBLUR.router, 'route', this.update_active);
        }

        if (!NEWSBLUR.Views.Rail.tracking_history) {
            NEWSBLUR.Views.Rail.tracking_history = true;

            var push_state = window.history.pushState;

            window.history.pushState = function () {
                var result = push_state.apply(window.history, arguments);
                _.defer(function () {
                    if (NEWSBLUR.app && NEWSBLUR.app.rail) {
                        NEWSBLUR.app.rail.update_active();
                    }
                });
                return result;
            };

            var replace_state = window.history.replaceState;

            window.history.replaceState = function () {
                var result = replace_state.apply(window.history, arguments);
                _.defer(function () {
                    if (NEWSBLUR.app && NEWSBLUR.app.rail) {
                        NEWSBLUR.app.rail.update_active();
                    }
                });
                return result;
            };
        }

        $(window).on('popstate.nb-rail', function () {
            _.defer(function () {
                self.update_active();
            });
        });

        this.update_active();
    },

    // Which rail item owns the current location. Feeds and folders belong to no
    // rail item, so they clear the highlight instead of leaving a stale one.
    update_active: function () {
        var path = window.location.pathname;
        var action = null;
        var root = NEWSBLUR.URLs['index'] || '/';
        var search_paths = [
            NEWSBLUR.URLs['search-page'] || '/search/',
            NEWSBLUR.URLs['unified-search']
        ];
        var briefs_path = NEWSBLUR.URLs['briefs-workspace'];
        var brief_prefix = NEWSBLUR.URLs['ai-brief-page'].split('{')[0];

        if (path === root || path === root + 'reader/' || path === root + 'reader') {
            action = 'dashboard';
        } else if (path.indexOf('/saved/knowledge') === 0) {
            action = 'knowledge';
        } else if (path.indexOf('/saved') === 0 || path.indexOf('/folder/saved') === 0) {
            action = 'saved';
        } else if (path === '/folder/everything') {
            action = 'all';
        } else if (_.some(search_paths, function (prefix) { return path.indexOf(prefix) === 0; })) {
            var params = new URLSearchParams(window.location.search);
            if (params.get('research') === 'history') {
                action = 'research';
            } else if (params.get('topics') === '1') {
                action = 'topics';
            } else {
                action = 'search';
            }
        } else if (path.indexOf('/add') === 0) {
            action = 'add';
        } else if (path.indexOf(briefs_path) === 0 || path.indexOf(brief_prefix) !== -1) {
            action = 'briefs';
        } else if (path.indexOf('/digest') === 0) {
            action = 'digest';
        }

        if (action) {
            this.set_active(action);
        } else {
            this.$('.NB-rail-item').removeClass('NB-active').removeAttr('aria-current');
        }
    },

    handle_item_click: function (e) {
        e.preventDefault();
        e.stopPropagation();

        var action = $(e.currentTarget).data('rail-action');
        var reader = NEWSBLUR.reader;
        var search_url = NEWSBLUR.URLs['search-page'] || '/search/';
        if (search_url.charAt(search_url.length - 1) !== '/') {
            search_url += '/';
        }

        // Commands such as theme, filters, preferences and account open a
        // dialog or change appearance; they must not clear the active route.
        if (_.contains([
            'dashboard', 'all', 'saved', 'search', 'topics', 'feed-health',
            'research', 'knowledge', 'digest', 'briefs', 'add'
        ], action)) {
            this.set_active(action);
        }

        switch (action) {
            case 'dashboard':
                reader.show_splash_page();
                break;
            case 'continue-reading':
                if (NEWSBLUR.ReaderContinue) {
                    NEWSBLUR.ReaderContinue.open();
                }
                break;
            case 'all':
                reader.open_river_stories();
                break;
            case 'saved':
                reader.open_starred_stories();
                break;
            case 'search':
                window.location.href = search_url;
                break;
            case 'topics':
                window.location.href = search_url + '?topics=1';
                break;
            case 'feed-health':
                reader.open_feed_health();
                break;
            case 'research':
                window.location.href = search_url + '?research=history';
                break;
            case 'knowledge':
                window.location.href = NEWSBLUR.URLs['knowledge-page'] || '/saved/knowledge';
                break;
            case 'digest':
                reader.open_ai_digest();
                break;
            case 'briefs':
                window.location.href = NEWSBLUR.URLs['briefs-workspace'];
                break;
            case 'add':
                // The rail owns the add entry now; the sidebar row and footer "+"
                // are gone. The popover carries a link to the full Add Site page.
                reader.open_add_feed_modal();
                break;
            case 'theme':
                this.toggle_theme();
                break;
            case 'filters':
                NEWSBLUR.Views.FilterDialog.open();
                break;
            case 'preferences':
                reader.open_preferences_modal();
                break;
            case 'account':
                reader.open_account_modal();
                break;
        }
    },

    toggle_theme: function () {
        var current = NEWSBLUR.assets.theme();
        NEWSBLUR.reader.switch_theme(current === 'dark' ? 'light' : 'dark');
    },

    set_active: function (action) {
        this.$('.NB-rail-item').removeClass('NB-active').removeAttr('aria-current');
        this.$('.NB-rail-item[data-rail-action="' + action + '"]').addClass('NB-active').attr('aria-current', 'page');
    },

    update_counts: function () {
        var counts = NEWSBLUR.assets.folders.unread_counts();
        var unread = (counts.ps || 0) + (counts.nt || 0);
        var saved = NEWSBLUR.assets.starred_count || 0;

        this.set_badge('all', unread);
        this.set_badge('saved', saved);
    },

    set_badge: function (name, count) {
        var $badge = this.$('.NB-rail-badge[data-rail-badge="' + name + '"]');
        var $item = $badge.closest('.NB-rail-item');
        if (!$item.data('base-label')) $item.data('base-label', $item.attr('aria-label') || '');

        if (!count) {
            $badge.addClass('NB-hidden').text('');
            $item.attr('aria-label', $item.data('base-label'));
            return;
        }

        // The count is a caption under the glyph, so it never covers the icon and
        // any number of digits fits. Keep the real count in the accessible name
        // even when the visual badge is hidden in the collapsed rail.
        $badge.removeClass('NB-hidden').text(count);
        $item.attr('aria-label', $item.data('base-label') + ' (' + count + ')');
    }
});
