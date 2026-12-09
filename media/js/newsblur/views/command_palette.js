/**
 * Command palette (U5).
 *
 * Cmd/Ctrl+K opens a single input that reaches every site, folder, saved search
 * and a handful of reader commands. The sidebar is fine for browsing; this is
 * for the case where you already know the name and do not want to hunt for it.
 *
 * The overlay is built by hand rather than on NEWSBLUR.Modal: it has to open and
 * close inside one frame while the user types, and simplemodal animates.
 */
NEWSBLUR.Views.CommandPalette = Backbone.View.extend({

    MAX_RESULTS: 40,

    initialize: function () {
        this.is_open = false;
        this.active_index = 0;
        this.items = [];
        this.build();
    },

    build: function () {
        var self = this;

        this.$input = $('<input type="text" class="NB-command-input" autocomplete="off" spellcheck="false">')
            .attr('placeholder', gettext('Jump to a site, folder, or command…'))
            .attr('aria-label', gettext('Search sites, folders, saved searches and commands'))
            .attr('role', 'combobox')
            .attr('aria-expanded', 'true')
            .attr('aria-controls', 'NB-command-results');

        this.$results = $('<ul class="NB-command-results" id="NB-command-results" role="listbox">');

        this.$el = $('<div class="NB-command-palette" role="dialog" aria-modal="true">')
            .attr('aria-label', gettext('Command palette'))
            .append($('<div class="NB-command-card">').append(this.$input, this.$results))
            .appendTo('body')
            .hide();

        this.$input.on('input', function () { self.render_results(); });
        this.$input.on('keydown', function (e) { self.handle_key(e); });
        this.$results.on('click', '.NB-command-result', function (e) {
            e.preventDefault();
            self.run_item(parseInt($(this).attr('data-index'), 10));
        });
        this.$el.on('mousedown', function (e) {
            if (e.target === self.$el[0]) self.close();
        });
    },

    open: function () {
        if (this.is_open) return;
        this.is_open = true;
        this.$previous_focus = $(document.activeElement);
        this.$el.show();
        this.$input.val('').trigger('input');
        this.$input.trigger('focus');
    },

    close: function () {
        if (!this.is_open) return;
        this.is_open = false;
        this.$el.hide();
        if (this.$previous_focus && this.$previous_focus.length) {
            this.$previous_focus.trigger('focus');
        }
    },

    toggle: function () {
        if (this.is_open) this.close(); else this.open();
    },

    // subsequence match with a preference for contiguous runs and word starts
    score: function (needle, haystack) {
        if (!needle) return 1;
        var text = haystack.toLowerCase();
        var query = needle.toLowerCase();
        var score = 0, index = 0, streak = 0;

        for (var i = 0; i < query.length; i++) {
            var found = text.indexOf(query[i], index);
            if (found === -1) return 0;
            if (found === index) {
                streak += 1;
                score += 6 + streak * 2;
            } else {
                streak = 0;
                score += 1;
            }
            if (found === 0 || /[\s\-_/·]/.test(text[found - 1])) score += 8;
            index = found + 1;
        }
        return score - Math.min(text.length, 200) * 0.02;
    },

    collect: function () {
        var items = [];
        var self = this;

        _.each(NEWSBLUR.assets.feeds.models, function (feed) {
            items.push({
                kind: 'feed',
                label: feed.get('feed_title'),
                hint: gettext('Site'),
                icon: 'feed',
                run: function () { NEWSBLUR.reader.open_feed(feed.id); }
            });
        });

        _.each(NEWSBLUR.assets.folders.models, function (folder) {
            var title = folder.get('folder_title');
            if (!title) return;
            items.push({
                kind: 'folder',
                label: title,
                hint: gettext('Folder'),
                icon: 'folder',
                run: function () {
                    $('.NB-feedlist .folder').filter(function () {
                        return $(this).find('.folder_title').first().text().trim() === title;
                    }).find('.folder_title').first().trigger('click');
                }
            });
        });

        _.each((NEWSBLUR.assets.saved_searches || []).models || NEWSBLUR.assets.saved_searches, function (search) {
            var name = search.get ? search.get('name') : search.name;
            if (!name) return;
            items.push({
                kind: 'search',
                label: name,
                hint: gettext('Saved search'),
                icon: 'search',
                run: function () {
                    $('.NB-feedlist .saved-search').filter(function () {
                        return $(this).text().trim() === name;
                    }).first().trigger('click');
                }
            });
        });

        items.push({
            kind: 'command', label: gettext('Toggle focus mode'), hint: gettext('Command'), icon: 'command',
            run: function () { NEWSBLUR.reader.toggle_focus_mode(); }
        });
        items.push({
            kind: 'command', label: gettext('Switch theme'), hint: gettext('Command'), icon: 'command',
            run: function () {
                var next = NEWSBLUR.assets.preference('theme') === 'dark' ? 'light' : 'dark';
                NEWSBLUR.reader.switch_theme(next);
            }
        });
        items.push({
            kind: 'command', label: gettext('Refresh feeds'), hint: gettext('Command'), icon: 'command',
            run: function () { NEWSBLUR.assets.refresh_feeds(); }
        });
        items.push({
            kind: 'command', label: gettext('Configure AI endpoint'), hint: gettext('Command'), icon: 'command',
            run: function () { NEWSBLUR.reader.open_ai_settings(); }
        });
        items.push({
            kind: 'command', label: gettext('Change language'), hint: gettext('Command'), icon: 'command',
            run: function () { NEWSBLUR.reader.open_language_modal(); }
        });
        items.push({
            kind: 'command', label: gettext('Turn on notifications'), hint: gettext('Command'), icon: 'command',
            run: function () { NEWSBLUR.push.enable(); }
        });
        items.push({
            kind: 'command', label: gettext('Turn off notifications'), hint: gettext('Command'), icon: 'command',
            run: function () { NEWSBLUR.push.disable(); }
        });
        items.push({
            kind: 'command', label: gettext('Send a test notification'), hint: gettext('Command'), icon: 'command',
            run: function () { NEWSBLUR.push.test(); }
        });
        items.push({
            kind: 'command', label: gettext('Rules'), hint: gettext('Command'), icon: 'command',
            run: function () { NEWSBLUR.reader.open_rules(); }
        });
        items.push({
            kind: 'command', label: gettext('Today\'s brief'), hint: gettext('Command'), icon: 'command',
            run: function () { NEWSBLUR.reader.open_brief(); }
        });
        items.push({
            kind: 'command', label: gettext('Feed health'), hint: gettext('Command'), icon: 'command',
            run: function () { NEWSBLUR.reader.open_feed_health(); }
        });
        items.push({
            kind: 'command', label: gettext('Preferences'), hint: gettext('Command'), icon: 'command',
            run: function () { NEWSBLUR.reader.open_preferences_modal(); }
        });
        items.push({
            kind: 'command', label: gettext('Keyboard shortcuts'), hint: gettext('Command'), icon: 'command',
            run: function () { NEWSBLUR.reader.open_keyboard_shortcuts_modal(); }
        });

        return items;
    },

    render_results: function () {
        var query = $.trim(this.$input.val());
        var all = this.collect();
        var scored = [];

        for (var i = 0; i < all.length; i++) {
            var s = this.score(query, all[i].label);
            if (!s) continue;
            scored.push({ score: s, item: all[i] });
        }

        scored.sort(function (a, b) { return b.score - a.score; });
        this.items = _.pluck(scored.slice(0, this.MAX_RESULTS), 'item');
        this.active_index = 0;
        this.paint();
    },

    paint: function () {
        var self = this;
        this.$results.empty();

        if (!this.items.length) {
            this.$results.append($('<li class="NB-command-empty">').text(gettext('No matches')));
            return;
        }

        _.each(this.items, function (item, index) {
            var $row = $('<li class="NB-command-result" role="option">')
                .attr('data-index', index)
                .attr('aria-selected', index === self.active_index ? 'true' : 'false')
                .toggleClass('NB-active', index === self.active_index)
                .append(
                    $('<span class="NB-command-label">').text(item.label),
                    $('<span class="NB-command-hint">').text(item.hint)
                );
            self.$results.append($row);
        });
    },

    move: function (delta) {
        if (!this.items.length) return;
        this.active_index = (this.active_index + delta + this.items.length) % this.items.length;
        this.paint();
        var $active = this.$results.find('.NB-command-result.NB-active');
        if ($active.length && $active[0].scrollIntoView) {
            $active[0].scrollIntoView({ block: 'nearest' });
        }
    },

    run_item: function (index) {
        var item = this.items[index];
        if (!item) return;
        this.close();
        item.run();
    },

    handle_key: function (e) {
        if (e.key === 'Escape') {
            e.preventDefault();
            e.stopPropagation();
            this.close();
        } else if (e.key === 'ArrowDown') {
            e.preventDefault();
            this.move(1);
        } else if (e.key === 'ArrowUp') {
            e.preventDefault();
            this.move(-1);
        } else if (e.key === 'Enter') {
            e.preventDefault();
            this.run_item(this.active_index);
        }
    }
});
