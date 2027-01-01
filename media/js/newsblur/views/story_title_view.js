
// Render a scope digest (topic or event) with its verified source list. Text
// goes through .text(); only http(s) links become anchors, so model output and
// feed metadata cannot inject markup or a javascript: URL.
function render_scope_digest($target, result) {
    result = result || {};
    var $box = $('<div class="NB-scope-digest"></div>');
    if (result.overview) {
        $box.append($('<p class="NB-scope-overview"></p>').text(result.overview));
    } else if (result.message) {
        $box.append($('<div class="NB-scope-message"></div>').text(result.message));
    } else if (result.status === 'pending' || result.status === 'running') {
        $box.append($('<div class="NB-scope-message"></div>').text(
            interpolate(gettext('Digest queued: %(count)s stories'), {count: result.story_count || 0}, true)
        ));
    }
    if (result.bullets && result.bullets.length) {
        var $bullets = $('<ul class="NB-scope-bullets"></ul>');
        _.each(result.bullets, function (bullet) {
            $bullets.append($('<li></li>').text(bullet));
        });
        $box.append($bullets);
    }
    var sections = result.sections || [];
    if (sections.length) {
        $box.append($('<div class="NB-scope-sources-title"></div>').text(gettext('Sources')));
        _.each(sections, function (section) {
            var $section = $('<div class="NB-scope-source"></div>');
            $section.append($('<div class="NB-scope-source-title"></div>').text(
                interpolate(gettext('%(title)s · %(count)s stories'), {
                    title: section.title || gettext('Untitled'),
                    count: section.count || 0
                }, true)
            ));
            if (section.line) {
                $section.append($('<div class="NB-scope-source-line"></div>').text(section.line));
            }
            var $stories = $('<ul class="NB-scope-source-stories"></ul>');
            var stories = section.stories || [];
            _.each(stories.slice(0, 3), function (story) {
                var $item = $('<li></li>');
                var permalink = story.permalink || '';
                if (/^https?:\/\//i.test(permalink)) {
                    $item.append($('<a target="_blank" rel="noopener noreferrer"></a>')
                        .attr('href', permalink)
                        .text(story.title || gettext('Untitled')));
                } else {
                    $item.append($('<span></span>').text(story.title || gettext('Untitled')));
                }
                $stories.append($item);
            });
            if ($stories.children().length) $section.append($stories);
            if (stories.length > 3) {
                $section.append($('<div class="NB-scope-more"></div>').text(
                    interpolate(gettext('…and %(count)s more'), {count: stories.length - 3}, true)
                ));
            }
            $box.append($section);
        });
    }
    if (result.input_truncated) {
        $box.append($('<div class="NB-scope-truncated"></div>').text(gettext('The input list was truncated.')));
    }
    $target.append($box);
}

// A digest over a few hundred stories is queued, so the dialog must follow the
// row to completion instead of leaving the reader with a stale "queued" line.
window.poll_scope_digest = window.poll_scope_digest || function ($target, result, attempt) {
    result = result || {};
    attempt = attempt || 0;
    if (!result.digest_id || ['pending', 'running'].indexOf(result.status) === -1) return;
    if (attempt > 150 || !$.contains(document, $target[0])) return;
    var url = (NEWSBLUR.URLs['ai-digest-detail'] || '').replace('{digest_id}', result.digest_id);
    if (!url) return;
    window.setTimeout(function () {
        if (!$.contains(document, $target[0])) return;
        $.getJSON(url).done(function (payload) {
            var digest = payload && payload.digest;
            if (!digest) return;
            $target.empty();
            render_scope_digest($target, digest);
            $(window).trigger('resize.simplemodal');
            window.poll_scope_digest($target, digest, attempt + 1);
        });
    }, 2000);
};

NEWSBLUR.Views.StoryTitleView = Backbone.View.extend({

    className: 'NB-story-title-container',

    events: {
        "dblclick .NB-story-title": "open_story_in_story_view",
        "click .NB-story-title": "click_card",
        "contextmenu .NB-story-title": "show_manage_menu_rightclick",
        "click .NB-story-manage-icon": "show_manage_menu",
        "click .NB-storytitles-sentiment": "show_manage_menu",
        "click .NB-story-event": "toggle_event",
        "click .NB-story-event-correct": "correct_event",
        "click .NB-event-ai": "analyze_event",
        "click .NB-event-ask": "ask_event",
        "click .NB-grid-card-save": "click_save",
        "click .NB-grid-card-read": "click_read",
        "click .NB-grid-card-train": "click_train",
        "click .NB-grid-card-more": "click_more",
        "click .NB-fulltext-select": "stop_fulltext_select",
        "click .NB-fulltext-select-wrap": "stop_fulltext_select",
        "change .NB-fulltext-select": "toggle_fulltext_select",
        "mouseenter .NB-story-title": "mouseenter_manage_icon",
        "mouseleave .NB-story-title": "mouseleave_manage_icon",
        "keydown .NB-storytitles-sentiment": "handle_icon_keydown",
        "keydown .NB-story-manage-icon": "handle_icon_keydown"
    },

    stop_fulltext_select: function (e) {
        e.stopPropagation();
    },

    toggle_fulltext_select: function (e) {
        e.stopPropagation();
        var $input = $(e.currentTarget);
        if (!$input.prop("checked") && $input.data("fulltext-limit")) {
            $input.prop("checked", false).removeData("fulltext-limit");
        }
        if (NEWSBLUR.FulltextSelection) {
            NEWSBLUR.FulltextSelection.toggle($input.val(), $input.prop("checked"), $input);
        }
    },

    // Keyboard parity for the two icon buttons: they were clickable divs, so
    // Tab never reached them and Enter/Space did nothing.
    handle_icon_keydown: function (e) {
        if (e.key !== 'Enter' && e.key !== ' ' && e.key !== 'Spacebar') return;
        e.preventDefault();
        e.stopPropagation();
        $(e.currentTarget).trigger('click');
    },

    initialize: function () {
        this.model.bind('change', this.toggle_classes, this);
        this.model.bind('change:read_status', this.toggle_read_status, this);
        this.model.bind('change:selected', this.switch_story_view, this);
        this.model.bind('change:selected', this.toggle_selected, this);
        this.model.bind('change:starred', this.toggle_starred, this);
        this.model.bind('change:intelligence', this.toggle_intelligence, this);
        this.collection.bind('render:intelligence', this.render_intelligence, this);
        this.model.story_title_view = this;

        // Listen for feed title changes to update grid/list/magazine views in real time
        this.story_feed = NEWSBLUR.assets.get_feed(this.model.get('story_feed_id'));
        if (this.story_feed) {
            this.listenTo(this.story_feed, 'change:feed_title', this.update_feed_title);
        }
    },

    update_feed_title: function () {
        if (this.story_feed) {
            this.$('.feed_title').text(this.story_feed.get('feed_title'));
        }
    },

    render: function () {
        var template_name = 'template';
        var story_layout = this.options.override_layout || NEWSBLUR.assets.view_setting(NEWSBLUR.reader.active_feed, 'layout');
        var pane_anchor = this.options.pane_anchor || (this.options.override_layout ? "west" : NEWSBLUR.assets.preference('story_pane_anchor'));

        if (this.options.is_list) template_name = "list_template";
        if (story_layout == 'split' && _.contains(['north', 'south'], pane_anchor)) template_name = "list_template";;
        if (this.options.is_grid) template_name = "grid_template";
        if (this.options.is_magazine) template_name = "magazine_template";
        // Grid browsing is a card-only surface: selection must never replace a
        // card with the legacy inline detail row. Article bodies open in
        // GridReaderView instead (R26-GRID-PURE).
        if (this.options.is_list || this.options.is_magazine) {
            if (this.model.get('selected')) template_name = "list_template";
        }

        // console.log(['render story title', template_name, this.$el[0], this.options.is_grid, this.show_image_preview(), this.options.override_layout, NEWSBLUR.assets.get_feed(this.model.get('story_feed_id'))]);
        this.$el.html(this[template_name]({
            story: this.model,
            feed: (this.options.override_layout == 'split' ||
                NEWSBLUR.reader.flags.river_view) &&
                NEWSBLUR.assets.get_feed(this.model.get('story_feed_id')),
            // grid_template always shows its source row, even outside a river.
            card_feed: NEWSBLUR.assets.get_feed(this.model.get('story_feed_id')),
            options: this.options,
            show_content_preview: this.show_content_preview(template_name),
            content_preview_class: this.get_content_preview_class(),
            show_image_preview: this.show_image_preview(),
            // story_title_view.js: a story without a picture gets no cover slot at all.
            has_card_image: this.has_card_image(),
            show_inline_author: story_layout == "list",
            pane_anchor: this.options.pane_anchor || (this.options.override_layout ? "west" : NEWSBLUR.assets.preference('story_pane_anchor'))
        }));
        this.$st = this.$(".NB-story-title");
        // Every image error handler inside this title (card image, offscreen probe)
        // needs the story context so image_fallback.js can authorize proxy retries
        // and honour the server-selected route (direct | proxy | unavailable).
        var image_context = {
            'data-nb-story-hash': this.model.get('story_hash') || '',
            'data-nb-image-route': this.model.image_route_mode() || ''
        };
        this.$el.attr(image_context);
        if (this.$st) this.$st.attr(image_context);
        this.render_event_link();
        this.toggle_classes();
        if (this.options.is_grid) {
            this.$el.removeClass('NB-selected');
            if (this.$st) this.$st.removeClass('NB-selected');
        }
        this.toggle_read_status();
        this.color_feedbar();
        this.color_feed_name();
        this.load_youtube_embeds();
        this.apply_classifier_filter_highlight();
        this.apply_search_highlight();
        if (this.options.is_grid) this.bind_grid_card_image();
        if (_.contains(['list', 'magazine'], story_layout) && this.show_image_preview()) this.watch_grid_image();
        if (_.contains(['split'], story_layout) && this.show_image_preview() && NEWSBLUR.assets.preference('feed_view_single_story')) this.watch_grid_image();
        if (NEWSBLUR.FulltextSelection) NEWSBLUR.FulltextSelection.sync_view(this);

        return this;
    },

    render_event_link: function () {
        // The badge is deliberately a button outside the story link: a button
        // nested in the anchor would navigate while trying to expand the event.
        var story_hash = this.model.get("story_hash");
        var event_count = this.model.get("event_count") || 0;
        var $container = this.$(".NB-story-title").first();
        // No server count means no visible sibling report: do not show a button
        // that can only answer "nothing here".
        if (!story_hash || event_count < 2 || !$container.length) return;
        var $button = $('<button type="button" class="NB-story-event"></button>')
            .attr("aria-expanded", "false")
            .attr("aria-label", interpolate("%(count)s reports in this event", { count: event_count }, true))
            .text(gettext("Event") + " " + event_count);
        $container.append($button);
    },

    toggle_event: function (e) {
        e.preventDefault();
        e.stopPropagation();
        var self = this;
        var $button = $(e.currentTarget);
        var $panel = $button.next(".NB-story-event-panel");
        if ($panel.length) {
            var open = $panel.toggle().is(":visible");
            $button.attr("aria-expanded", open ? "true" : "false");
            return;
        }
        var story_hash = this.model.get("story_hash");
        if (!story_hash) return;
        $button.prop("disabled", true);
        $.ajax({
            url: NEWSBLUR.URLs["event-cluster"].replace("{story_hash}", encodeURIComponent(story_hash)),
            dataType: "json"
        }).done(function (data) {
            self.render_event_panel($button, data.cluster);
        }).fail(function () {
            self.render_event_panel($button, null, gettext("Could not load related reports."));
        }).always(function () {
            $button.prop("disabled", false);
        });
    },

    render_event_panel: function ($button, cluster, error) {
        var $panel = $('<div class="NB-story-event-panel"></div>');
        if (error) {
            $panel.append($('<div class="NB-story-event-empty"></div>').text(error));
        } else if (!cluster || !cluster.members || cluster.members.length < 2) {
            $panel.append($('<div class="NB-story-event-empty"></div>').text(gettext("No other reports yet.")));
        } else {
            var summary = interpolate(
                gettext("%(count)s reports from %(sources)s sources"),
                { count: cluster.story_count, sources: cluster.source_count },
                true
            );
            var current_hash = this.model.get("story_hash");
            $panel.append($('<div class="NB-story-event-summary"></div>').text(summary));
            var event_hash = cluster.representative ? cluster.representative.story_hash : current_hash;
            $panel.append(
                $('<button type="button" class="NB-event-ai"></button>')
                    .text(gettext("AI cross-source analysis"))
                    .attr("data-story-hash", event_hash)
            );
            $panel.append(
                $('<button type="button" class="NB-event-ask"></button>')
                    .text(gettext("Ask about this event"))
                    .attr("data-story-hash", event_hash)
            );
            $panel.append($('<div class="NB-story-event-timeline-title"></div>').text(gettext("Report timeline")));
            var $list = $('<ul class="NB-story-event-list"></ul>');
            _.each(cluster.members, function (member) {
                var $item = $('<li></li>');
                if (member.story_hash === current_hash) $item.addClass("NB-story-event-current");
                var $link = $('<a target="_blank" rel="noopener noreferrer"></a>')
                    .attr("href", member.story_permalink || "#")
                    .text(member.story_title || gettext("Untitled"));
                if (!member.story_permalink) $link.removeAttr("href");
                $item.append($link);
                if (member.feed_title) {
                    $item.append($('<span class="NB-story-event-source"></span>').text(" · " + member.feed_title));
                }
                if (member.story_date) {
                    var when = new Date(member.story_date);
                    if (!isNaN(when.getTime())) {
                        $item.append($('<time class="NB-story-event-time"></time>')
                            .attr("datetime", member.story_date)
                            .text(when.toLocaleString()));
                    }
                }
                if (member.story_hash === current_hash) {
                    $item.append($('<span class="NB-story-event-current-label"></span>').text(gettext("This report")));
                }
                var $actions = $('<span class="NB-story-event-actions"></span>');
                $actions.append(
                    $('<button type="button" class="NB-story-event-correct"></button>')
                        .attr("data-action", "exclude")
                        .attr("data-target", member.story_hash)
                        .text(gettext("Not the same event"))
                );
                $actions.append(
                    $('<button type="button" class="NB-story-event-correct"></button>')
                        .attr("data-action", "representative")
                        .attr("data-target", member.story_hash)
                        .text(gettext("Use as representative"))
                );
                $item.append($actions);
                $list.append($item);
            });
            $panel.append($list);
        }
        $button.attr("aria-expanded", "true").after($panel);
    },

    analyze_event: function (e) {
        e.preventDefault();
        e.stopPropagation();
        var $button = $(e.currentTarget);
        var story_hash = $button.attr("data-story-hash") || this.model.get("story_hash");
        if (!story_hash || $button.prop("disabled")) return;
        $button.prop("disabled", true);
        var $panel = $button.closest(".NB-story-event-panel");
        $panel.find(".NB-event-ai-result").remove();
        $.ajax({
            url: NEWSBLUR.URLs["ai-scope-digest"],
            type: "POST",
            dataType: "json",
            contentType: "application/json",
            headers: {"X-CSRFToken": NEWSBLUR.csrf_token()},
            data: JSON.stringify({kind: "event", story_hash: story_hash})
        }).done(function (result) {
            $button.prop("disabled", false);
            var $result = $('<div class="NB-event-ai-result"></div>');
            $panel.append($result);
            render_scope_digest($result, result);
            $(window).trigger('resize.simplemodal');
            window.poll_scope_digest($result, result);
        }).fail(function () {
            $button.prop("disabled", false);
            $panel.append($('<div class="NB-event-ai-result"></div>').text(gettext("Could not analyze this event.")));
        });
    },

    ask_event: function (e) {
        e.preventDefault();
        e.stopPropagation();
        var story_hash = $(e.currentTarget).attr("data-story-hash") || this.model.get("story_hash");
        if (story_hash && NEWSBLUR.Views.AskDialog) {
            NEWSBLUR.Views.AskDialog.open({kind: "event", story_hash: story_hash});
        }
    },

    correct_event: function (e) {
        e.preventDefault();
        e.stopPropagation();
        var self = this;
        var $control = $(e.currentTarget);
        var action = $control.attr("data-action");
        var target = $control.attr("data-target");
        if (!action || !target) return;
        $control.prop("disabled", true);
        $.ajax({
            url: NEWSBLUR.URLs["event-cluster-correct"],
            type: "POST",
            dataType: "json",
            headers: {"X-CSRFToken": NEWSBLUR.csrf_token()},
            data: {
                action: action,
                story_hash: this.model.get("story_hash"),
                target_hash: target
            }
        }).done(function () {
            var $button = self.$(".NB-story-event").first();
            self.$(".NB-story-event-panel").remove();
            $button.attr("aria-expanded", "false").trigger("click");
        }).fail(function () {
            $control.prop("disabled", false);
            $control.text(gettext("Could not save the correction."));
        });
    },

    bind_grid_card_image: function () {
        var $image = this.$('.NB-grid-card-image');
        var $media = this.$('.NB-grid-card-media');
        var self = this;

        // Only a card whose picture died after rendering reaches this tint: cards
        // without a picture never get a cover slot in the first place.
        var tint = function () {
            var feed = NEWSBLUR.assets.get_feed(self.model.get('story_feed_id'));
            var color = feed && (feed.get('favicon_color') || feed.get('favicon_fade'));
            if (color && $media.length) {
                $media[0].style.setProperty('--nb-card-media-tint', '#' + color);
            }
        };

        if (!$image.length) return;

        // image_fallback.js already retried the URL through /imageproxy. When that
        // failed too, keep the cover slot and swap in the placeholder so the card
        // does not reflow under the reader's cursor.
        $image.on('nb-image-failed', function () {
            $(this).remove();
            if (!$media.find('.NB-grid-card-placeholder').length) {
                $media.prepend('<div class="NB-grid-card-placeholder"><span class="NB-grid-card-placeholder-mark"></span></div>');
            }
            tint();
        });
        if ($image[0].complete && $image[0].naturalWidth === 0) $image.trigger('nb-image-failed');
    },

    // A search result shows why it matched: every typed word is marked in the
    // headline, the author and the preview, using the same mark plugin the
    // classifier filter already relies on.
    apply_search_highlight: function () {
        var reader = NEWSBLUR.reader;
        if (!reader || !reader.flags.searching || !reader.flags.search) return;

        var $targets = this.$('.NB-storytitles-title, .NB-storytitles-content-preview, .NB-storytitles-author');
        if (!$targets.length) return;

        _.each(String(reader.flags.search).split(/\s+/), function (term) {
            if (term.length < 2) return;
            $targets.mark(term, {
                className: 'NB-search-highlight',
                separateWordSearch: false,
                acrossElements: true,
                caseSensitive: false
            });
        });
    },

    apply_classifier_filter_highlight: function () {
        var filter = NEWSBLUR.reader.flags['classifier_filter'];
        if (!filter || !filter.value || !NEWSBLUR.classifier_filter_utils) return;

        var selector = NEWSBLUR.classifier_filter_utils.story_title_highlight_selector(filter.type);
        if (selector) {
            this.$(selector).mark(filter.value, {
                className: 'NB-classifier-filter-highlight',
                separateWordSearch: false,
                acrossElements: true,
                caseSensitive: false
            });
        }

        if (filter.type !== 'url') return;
        var permalink = this.model.get('story_permalink') || '';
        var match_index = permalink.toLowerCase().indexOf(String(filter.value).toLowerCase());
        if (match_index === -1) return;

        var before = permalink.slice(0, match_index);
        var match = permalink.slice(match_index, match_index + String(filter.value).length);
        var after = permalink.slice(match_index + String(filter.value).length);
        var $url_match = $.make('div', { className: 'NB-storytitles-classifier-url' }, [
            $.make('span', { className: 'NB-storytitles-classifier-url-label' }, gettext('URL')),
            $.make('span', before),
            $.make('mark', { className: 'NB-classifier-filter-highlight' }, match),
            $.make('span', after)
        ]);
        this.$('.story_title').first().append($url_match);
    },

    // story_title_view.js: dir="auto" isolates feed titles, story titles, authors, previews and
    // dates, so mixed scripts keep their punctuation and truncate at the end of their own text
    // in both LTR and RTL interfaces (see media/css/reader/reader_rtl.css).
    template: _.template('\
        <div class="NB-story-title NB-story-title-split <% if (!show_content_preview) { %>NB-story-title-hide-preview<% } %> <% if (show_image_preview) { %>NB-has-image<% } %>" data-fulltext-state="<%= story.fulltext_state().key %>">\
            <div class="NB-storytitles-feed-border-inner"></div>\
            <div class="NB-storytitles-feed-border-outer"></div>\
<% var fulltext_cached = story.get("cached_fulltext") || {}; var fulltext_state = story.fulltext_state(); %>\
            <label class="NB-fulltext-select-wrap" title="<%= gettext(\'Select for full-text preparation\') %>">\
                <input type="checkbox" class="NB-fulltext-select" value="<%- story.get("story_hash") %>" <% if (fulltext_cached.available) { %>disabled<% } %> aria-label="<%= gettext(\'Select for full-text preparation\') %>">\
            </label>\
            <a href="<%- story.safe_permalink() %>" class="story_title NB-hidden-fade">\
                <div class="NB-storytitles-sentiment" role="button" aria-label="<%= gettext(\'Train this story\') %>"></div>\
                <div class="NB-story-manage-icon" role="button" aria-label="<%= gettext(\'Story options\') %>"></div>\
                <% if (show_image_preview && story.image_url()) { %>\
                    <div class="NB-storytitles-story-image-container">\
                        <div class="NB-storytitles-story-image" <% if (story.image_url()) { %>style="background-image: none, url(\'<%= story.image_url() %>\');"<% } %>></div>\
                    </div>\
                <% } %>\
                <% if (feed) { %>\
                    <div class="NB-story-feed">\
                        <%= $.favicon_html(feed) %>\
                        <span class="feed_title" dir="auto"><%- feed.get("feed_title") %></span>\
                    </div>\
                <% } %>\
                <div class="NB-storytitles-star"></div>\
                <span class="NB-storytitles-title" dir="auto"><%- story.get("story_title") %></span>\
                <% if (pane_anchor != "west") { %>\
                    <% if (story.story_authors()) { %><span class="NB-middot">&middot;</span><% } %>\
                    <span class="NB-storytitles-author" dir="auto"><%- story.story_authors() %></span>\
                <% } %>\
                <% if (show_content_preview) { %>\
                    <div class="NB-storytitles-content-preview <%= content_preview_class %>" dir="auto"><%= show_content_preview %></div>\
                <% } %>\
                <div class="NB-story-title-split-bottom">\
                    <span class="story_date NB-hidden-fade" dir="auto"><%- story.formatted_short_date() %></span>\
                    <% if (pane_anchor == "west") { %>\
                        <% if (story.story_authors()) { %><span class="NB-middot">&middot;</span><% } %>\
                        <span class="NB-storytitles-author" dir="auto"><%- story.story_authors() %></span>\
                    <% } %>\
                    <span class="NB-story-fulltext-state NB-fulltext-state-<%= fulltext_state.key %>" title="<%= fulltext_state.title %>" aria-label="<%= fulltext_state.label %>"><span class="NB-fulltext-state-dot" aria-hidden="true"></span><%= fulltext_state.label %></span>\
                </div>\
            </a>\
        </div>\
        <div class="NB-story-detail"></div>\
    '),

    list_template: _.template('\
        <div class="NB-story-title NB-story-title-list <% if (!show_content_preview) { %>NB-story-title-hide-preview<% } %> <% if (show_image_preview) { %>NB-has-image<% } %>" data-fulltext-state="<%= story.fulltext_state().key %>">\
            <div class="NB-storytitles-feed-border-inner"></div>\
            <div class="NB-storytitles-feed-border-outer"></div>\
<% var fulltext_cached = story.get("cached_fulltext") || {}; var fulltext_state = story.fulltext_state(); %>\
            <label class="NB-fulltext-select-wrap" title="<%= gettext(\'Select for full-text preparation\') %>">\
                <input type="checkbox" class="NB-fulltext-select" value="<%- story.get("story_hash") %>" <% if (fulltext_cached.available) { %>disabled<% } %> aria-label="<%= gettext(\'Select for full-text preparation\') %>">\
            </label>\
            <a href="<%- story.safe_permalink() %>" class="story_title NB-hidden-fade">\
                <div class="NB-storytitles-sentiment" role="button" aria-label="<%= gettext(\'Train this story\') %>"></div>\
                <div class="NB-story-manage-icon" role="button" aria-label="<%= gettext(\'Story options\') %>"></div>\
                <% if (show_image_preview && story.image_url()) { %>\
                    <div class="NB-storytitles-story-image-container">\
                        <div class="NB-storytitles-story-image" <% if (story.image_url()) { %>style="background-image: none, url(\'<%= story.image_url() %>\');"<% } %>></div>\
                    </div>\
                <% } %>\
                <% if (feed) { %>\
                    <div class="NB-story-feed">\
                        <%= $.favicon_html(feed) %>\
                        <span class="feed_title" dir="auto"><%- feed.get("feed_title") %></span>\
                        <span class="NB-middot">&middot;</span>\
                        <span class="story_date NB-hidden-fade" dir="auto"><%- story.formatted_short_date() %></span>\
                    </div>\
                <% } %>\
                <div class="NB-storytitles-star"></div>\
                <span class="NB-storytitles-title" dir="auto"><%- story.get("story_title") %></span>\
                <% if (story.story_authors()) { %><span class="NB-middot">&middot;</span><% } %>\
                <span class="NB-storytitles-author" dir="auto"><%- story.story_authors() %></span>\
                <% if (show_content_preview) { %>\
                    <div class="NB-storytitles-content-preview <%= content_preview_class %>" dir="auto"><%= show_content_preview %></div>\
                <% } %>\
            </a>\
            <div class="NB-story-title-list-bottom">\
                <% if (!feed) { %>\
                    <span class="story_date NB-hidden-fade" dir="auto"><%- story.formatted_short_date() %></span>\
                <% } %>\
                <span class="NB-story-fulltext-state NB-fulltext-state-<%= fulltext_state.key %>" title="<%= fulltext_state.title %>" aria-label="<%= fulltext_state.label %>"><span class="NB-fulltext-state-dot" aria-hidden="true"></span><%= fulltext_state.label %></span>\
            </div>\
        </div>\
        <div class="NB-story-detail"></div>\
    '),

    // story_title_view.js: the grid card is a self-contained card: optional cover
    // image, source row, title, optional preview and a footer with the relative age.
    // The whole card is one link; the buttons in the corner are the only in-card
    // actions (grid_reader_view.js handles the click-to-read overlay). Stories with
    // no picture in their content get no cover slot at all, so the card is sized by
    // its text instead of a forced empty frame.
    grid_template: _.template('\
        <div class="NB-story-title NB-story-title-grid NB-grid-card<% if (!show_content_preview) { %> NB-story-title-hide-preview<% } %><% if (has_card_image) { %> NB-grid-card-has-media<% } else { %> NB-grid-card-no-media<% } %>" data-fulltext-state="<%= story.fulltext_state().key %>">\
            <div class="NB-storytitles-feed-border-inner"></div>\
            <div class="NB-storytitles-feed-border-outer"></div>\
<% var fulltext_cached = story.get("cached_fulltext") || {}; var fulltext_state = story.fulltext_state(); %>\
            <label class="NB-fulltext-select-wrap" title="<%= gettext(\'Select for full-text preparation\') %>">\
                <input type="checkbox" class="NB-fulltext-select" value="<%- story.get("story_hash") %>" <% if (fulltext_cached.available) { %>disabled<% } %> aria-label="<%= gettext(\'Select for full-text preparation\') %>">\
            </label>\
            <% if (has_card_image) { %>\
                <div class="NB-grid-card-media">\
                    <img class="NB-grid-card-image" src="<%= story.image_url() %>" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">\
                </div>\
            <% } %>\
            <span class="NB-grid-card-unread"></span>\
            <div class="NB-grid-card-body">\
                <% if (card_feed) { %>\
                    <div class="NB-story-feed">\
                        <%= $.favicon_html(card_feed) %>\
                        <span class="feed_title" dir="auto"><%- card_feed.get("feed_title") %></span>\
                    </div>\
                <% } %>\
                <a href="<%- story.safe_permalink() %>" class="story_title NB-hidden-fade">\
                    <div class="NB-storytitles-star"></div>\
                    <div class="NB-storytitles-sentiment" role="button" aria-label="<%= gettext(\'Train this story\') %>"></div>\
                    <div class="NB-story-manage-icon" role="button" aria-label="<%= gettext(\'Story options\') %>"></div>\
                    <span class="NB-storytitles-title" dir="auto"><%- story.get("story_title") %></span>\
                    <% if (show_content_preview) { %>\
                        <div class="NB-storytitles-content-preview <%= content_preview_class %>" dir="auto"><%= show_content_preview %></div>\
                    <% } %>\
                </a>\
            </div>\
            <div class="NB-storytitles-grid-bottom NB-grid-card-footer">\
                <span class="NB-grid-card-meta">\
                    <span class="story_date NB-hidden-fade" dir="auto"><%- story.formatted_relative_date() %></span>\
                    <% if (story.story_authors()) { %><span class="NB-middot">&middot;</span><span class="NB-storytitles-author" dir="auto"><%- story.story_authors() %></span><% } %>\
                    <span class="NB-story-fulltext-state NB-fulltext-state-<%= fulltext_state.key %>" title="<%= fulltext_state.title %>" aria-label="<%= fulltext_state.label %>"><span class="NB-fulltext-state-dot" aria-hidden="true"></span><%= fulltext_state.label %></span>\
                </span>\
                <div class="NB-grid-card-actions">\
                    <button type="button" class="NB-grid-card-action NB-grid-card-save" title="<%= gettext("Save story") %>" aria-label="<%= gettext("Save story") %>"><span class="NB-grid-card-icon NB-grid-card-icon-save" aria-hidden="true"></span></button>\
                    <button type="button" class="NB-grid-card-action NB-grid-card-read" title="<%= story.get("read_status") ? gettext("Mark as unread") : gettext("Mark as read") %>" aria-label="<%= story.get("read_status") ? gettext("Mark as unread") : gettext("Mark as read") %>"><span class="NB-grid-card-icon NB-grid-card-icon-read" aria-hidden="true"></span></button>\
                    <button type="button" class="NB-grid-card-action NB-grid-card-train" title="<%= gettext("Train this story") %>" aria-label="<%= gettext("Train this story") %>"><span class="NB-grid-card-icon NB-grid-card-icon-train" aria-hidden="true"></span></button>\
                    <button type="button" class="NB-grid-card-action NB-grid-card-more" title="<%= gettext("More actions") %>" aria-label="<%= gettext("More actions") %>"><span class="NB-grid-card-icon NB-grid-card-icon-more" aria-hidden="true"></span></button>\
                </div>\
            </div>\
        </div>\
    '),

    magazine_template: _.template('\
        <div class="NB-story-title NB-story-title-magazine <% if (!show_content_preview) { %>NB-story-title-hide-preview<% } %>" data-fulltext-state="<%= story.fulltext_state().key %>">\
            <div class="NB-storytitles-feed-border-inner"></div>\
            <div class="NB-storytitles-feed-border-outer"></div>\
<% var fulltext_cached = story.get("cached_fulltext") || {}; var fulltext_state = story.fulltext_state(); %>\
            <label class="NB-fulltext-select-wrap" title="<%= gettext(\'Select for full-text preparation\') %>">\
                <input type="checkbox" class="NB-fulltext-select" value="<%- story.get("story_hash") %>" <% if (fulltext_cached.available) { %>disabled<% } %> aria-label="<%= gettext(\'Select for full-text preparation\') %>">\
            </label>\
            <% if (story.image_url()) { %>\
                <div class="NB-storytitles-story-image-container">\
                    <div class="NB-storytitles-story-image" <% if (story.image_url()) { %>style="background-image: none, url(\'<%= story.image_url() %>\');"<% } %>></div>\
                </div>\
            <% } %>\
            <div class="NB-storytitles-content">\
                <% if (feed) { %>\
                    <div class="NB-story-feed">\
                        <%= $.favicon_html(feed) %>\
                        <span class="feed_title" dir="auto"><%- feed.get("feed_title") %></span>\
                    </div>\
                <% } %>\
\
                <a href="<%- story.safe_permalink() %>" class="story_title NB-hidden-fade">\
                    <div class="NB-storytitles-star"></div>\
                    <div class="NB-storytitles-sentiment" role="button" aria-label="<%= gettext(\'Train this story\') %>"></div>\
                    <div class="NB-story-manage-icon" role="button" aria-label="<%= gettext(\'Story options\') %>"></div>\
                    <span class="NB-storytitles-title" dir="auto"><%- story.get("story_title") %></span>\
                    <% if (show_content_preview) { %>\
                        <div class="NB-storytitles-content-preview <%= content_preview_class %>" dir="auto"><%= show_content_preview %></div>\
                    <% } %>\
                </a>\
            </div>\
            <div class="NB-storytitles-magazine-bottom">\
                <span class="story_date NB-hidden-fade" dir="auto"><%- story.formatted_short_date() %></span>\
                <% if (story.story_authors()) { %><span class="NB-middot">&middot;</span><% } %>\
                <span class="NB-storytitles-author" dir="auto"><%- story.story_authors() %></span>\
                <span class="NB-story-fulltext-state NB-fulltext-state-<%= fulltext_state.key %>" title="<%= fulltext_state.title %>" aria-label="<%= fulltext_state.label %>"><span class="NB-fulltext-state-dot" aria-hidden="true"></span><%= fulltext_state.label %></span>\
            </div>\
        </div>\
        <div class="NB-story-detail"></div>\
    '),

    render_inline_story_detail: function (temporary_text) {
        // console.log(['render_inline_story_detail', this.model.get('story_title')]);
        if (NEWSBLUR.reader.story_view == 'text' || temporary_text) {
            this.text_view = new NEWSBLUR.Views.TextTabView({
                el: null,
                inline_story_title: true,
                temporary: !!temporary_text
            });
            this.text_view.fetch_and_render(this.model, temporary_text);
            this.$(".NB-story-detail").html(this.text_view.$el);
            this.text_view.story_detail.attach_handlers();
            this.text_view.setElement(this.text_view.$el);
            this.text_view.story_detail.setElement(this.text_view.story_detail.$el);
        } else {
            this.story_detail = new NEWSBLUR.Views.StoryDetailView({
                model: this.model,
                collection: this.model.collection,
                tagName: 'div',
                inline_story_title: true
            }).render();
            this.$(".NB-story-detail").html(this.story_detail.$el);
            this.story_detail.attach_handlers();
            this.story_detail.setElement(this.story_detail.$el);
        }
        var scroller = document.getElementById('story_titles');
        if (this.model.get('selected') && scroller && scroller.contains(this.el) &&
            NEWSBLUR.reader && NEWSBLUR.reader.is_phone_width &&
            NEWSBLUR.reader.is_phone_width() && NEWSBLUR.app &&
            NEWSBLUR.app.story_titles && NEWSBLUR.app.story_titles.stop_scroll_animation) {
            // A selected-row scroll animation can finish after the inline
            // detail replaces that row and pull the headline under the sticky
            // phone bar. The reveal below owns the initial reading position.
            NEWSBLUR.app.story_titles.stop_scroll_animation();
        }
        if (NEWSBLUR.reader && NEWSBLUR.reader.sync_mobile_story_chrome) {
            NEWSBLUR.reader.sync_mobile_story_chrome();
        }
        this.reveal_mobile_target(true);
        NEWSBLUR.reader.watch_inline_content(this.model, this.el);
        if (NEWSBLUR.reader && NEWSBLUR.reader.complete_mobile_story_focus_handoff) {
            NEWSBLUR.reader.complete_mobile_story_focus_handoff(this.model);
        }
    },

    render_magazine_story_detail: function () {
        this.render_inline_story_detail();
    },

    destroy: function () {
        // console.log(["destroy story title", this.model.get('story_title')]);
        if (this.text_view) {
            this.text_view.destroy();
        }
        if (this.story_detail) {
            this.story_detail.destroy();
        }
        this.model.unbind(null, null, this);
        this.collection.unbind(null, null, this);
        this.remove();
    },

    destroy_inline_story_detail: function () {
        var reader = NEWSBLUR.reader;
        if (reader && reader.inline_observed_el === this.el) {
            reader.inline_observer.disconnect();
            if (reader.inline_size_observer) reader.inline_size_observer.disconnect();
            reader.inline_observed_el = reader.inline_reading_anchor = null;
            reader.cancel_inline_restore();
        }
        if (this.story_detail) {
            this.story_detail.destroy();
        }
        if (this.text_view) {
            this.text_view.destroy();
        }
        // this.$(".NB-story-detail").empty();
    },

    // Scroll only the missing distance inside the reading pane, without
    // focusing anything. The phone rail and Ask share the space below it.
    reveal_mobile_target: function (reading, include_body) {
        var scroller = document.getElementById('story_titles');
        if (!scroller || !scroller.contains(this.el) || !NEWSBLUR.reader.is_phone_width() ||
            !!this.model.get('selected') !== reading) return;
        var target = reading ? this.el.querySelector('.NB-story-mobile-bar') : this.el;
        if (!target || !target.getClientRects().length) return;
        var box = target.getBoundingClientRect();
        if (!box.height) return;
        var bounds = NEWSBLUR.reader.inline_bounds(scroller);
        var top = bounds.top, bottom = bounds.bottom;
        if (bottom <= top || bounds.right <= bounds.left) return;
        var safe_top = top;
        if (reading) {
            var safe = NEWSBLUR.reader.inline_bounds(scroller, target);
            if (safe.top > safe_top) safe_top = safe.top;
        }
        // On short screens the title link takes priority over its preview.
        if (!reading && box.height > bottom - top) {
            var title = this.el.querySelector('.story_title .NB-storytitles-title');
            if (title) box = title.getBoundingClientRect();
        }
        // A Magazine card can be much taller than the bar. Leave room for
        // that card now, so Back does not have to scroll a whole card later.
        var end = box.bottom;
        var headline = null;
        if (reading) {
            headline = this.el.querySelector('.NB-story-detail .NB-feed-story-title');
            if (headline && headline.getClientRects().length) {
                var first_line = headline.getClientRects()[0];
                var line_height = parseFloat(window.getComputedStyle(headline).lineHeight) || first_line.height;
                end = Math.max(end, Math.min(first_line.top + line_height, box.top + bottom - top));
            }
        }
        if (reading && this.mobile_card_height) {
            end = Math.max(end, box.top + Math.min(this.mobile_card_height, bottom - top));
        }
        if (reading && include_body) {
            var paragraph = this.el.querySelector('.NB-story-detail .NB-feed-story-content p');
            if (paragraph) {
                var range = document.createRange();
                range.selectNodeContents(paragraph);
                var first = Array.from(range.getClientRects()).find(function (r) { return r.width && r.height; });
                if (first) end = Math.max(end, Math.min(first.bottom + 2, box.top + bottom - top));
            }
        }
        var headline_visible = !!(reading && headline && headline.getClientRects().length);
        var content_top = headline_visible ? headline.getBoundingClientRect().top : box.top;
        var guard_top = headline_visible ? safe_top : top;
        var delta = content_top < guard_top ? Math.floor(content_top - guard_top)
            : end > bottom ? Math.ceil(end - bottom) : 0;
        if (!delta) return;
        if (!reading || !include_body) {
            if (reading && NEWSBLUR.app && NEWSBLUR.app.story_titles &&
                NEWSBLUR.app.story_titles.stop_scroll_animation) {
                NEWSBLUR.app.story_titles.stop_scroll_animation();
            }
            scroller.scrollTop += delta;
            return;
        }

        // Text can arrive during the selected-row animation. Stopping it
        // skips onAfter, so release that animation's owned guard and transfer
        // the protection to this single scroll event.
        var flags = NEWSBLUR.reader.flags, titles = NEWSBLUR.app.story_titles;
        if (titles.release_body_reveal) titles.release_body_reveal();
        var had_opening_story = !!flags.opening_story;
        if (titles.release_opening_story) titles.release_opening_story();
        if (had_opening_story) $(scroller).stop(true, false);
        var guard = {}, timeout, observer;
        function release() {
            if (titles.release_body_reveal !== release) return;
            titles.release_body_reveal = null;
            if (flags.opening_story === guard) flags.opening_story = false;
            window.clearTimeout(timeout);
            if (observer) observer.disconnect();
            document.removeEventListener('visibilitychange', release);
            window.removeEventListener('pagehide', release);
            // A timeout or page hide can precede delivery of the combined
            // scroll event. Keep the last programmatic offset for that event.
            if (!release.scroll_input && scroller.isConnected) titles.last_scroll_top = scroller.scrollTop;
        }
        titles.release_body_reveal = release;
        flags.opening_story = guard;
        try {
            // The reader releases in the native handler's finally. No frame
            // callback is required if that event never arrives or is deferred.
            document.addEventListener('visibilitychange', release);
            window.addEventListener('pagehide', release);
            observer = new MutationObserver(function () {
                if (!scroller.isConnected) release();
            });
            observer.observe(document.documentElement, { childList: true, subtree: true });
            timeout = window.setTimeout(release, 250);
            var previous = scroller.scrollTop;
            scroller.scrollTop += delta;
            // A late or duplicate event at the same offset is not new movement.
            titles.last_scroll_top = scroller.scrollTop;
            if (titles.last_scroll_top === previous || document.hidden || !scroller.isConnected) release();
        } catch (error) {
            release();
            throw error;
        }
    },

    collapse_story: function (options) {
        this.model.set('selected', false, options);
        NEWSBLUR.app.story_titles.fill_out();
    },

    render_intelligence: function (options) {
        options = options || {};
        var score = this.model.score();
        var unread_view = NEWSBLUR.reader.get_unread_view_score();
        // console.log(['render_intelligence', score, unread_view, this.model.get('visible'), this.model.get('story_title')]);

        if (score >= unread_view) {
            this.$el.removeClass('NB-hidden');
            this.$st.removeClass('NB-hidden');
            this.model.set('visible', true);
        } else {
            this.$el.addClass('NB-hidden');
            this.$st.addClass('NB-hidden');
            this.model.set('visible', false);
        }
    },

    show_content_preview: function (template_name) {
        var preference = NEWSBLUR.assets.preference('show_content_preview');
        if (!preference || preference === 'title') return false;

        // For add site view, return full content - CSS will handle line clamping
        if (this.options.in_add_site_view) {
            var full_content = this.model.content_preview('story_content', 2000) || " ";
            var pruned_title = this.model.content_preview('story_title');
            var add_site_content = this.strip_repeated_title(full_content, pruned_title);
            if (add_site_content === false) return false;
            if (add_site_content.length < 30) return false;
            return add_site_content;
        }

        var max_length = preference == 'small' ? 300 : preference == 'medium' ? 600 : 1000;

        if (_.contains(['grid_template', 'magazine_template'], template_name)) {
            max_length = preference == 'small' ? 500 : preference == 'medium' ? 1000 : 1500;
            // A card without a cover has the whole body for text, so give it more
            // of the story instead of leaving a hole above the footer.
            if (template_name == 'grid_template' && !this.has_card_image()) max_length = 2000;
            var preserve_paragraphs = true;
            return this.model.content_preview('story_content', max_length, preserve_paragraphs) || " ";
        }
        var pruned_description = this.model.content_preview('story_content', max_length) || " ";
        var pruned_title = this.model.content_preview('story_title');
        var deduped = this.strip_repeated_title(pruned_description, pruned_title);

        if (deduped === false) return false;
        if (deduped.length < 30) return false;

        return deduped;
    },

    // Telegram channels and newsletter mirrors open the body with the headline,
    // so the preview repeated the sentence the reader had just read. The old
    // check compared the first 30 characters of each string, which missed
    // titles shorter than that and bodies that spell the title with different
    // spacing, such as "Datura OS ( @OldA )" against "Datura OS (@OldA)".
    // story_title_view.js: strip the repeated headline and keep what the body
    // actually adds. Returns the description unchanged, false when nothing is
    // left worth showing, or the remainder.
    strip_repeated_title: function (description, title) {
        var body = (description || '').replace(/\s+/g, ' ').trim();
        var headline = (title || '').replace(/\s+/g, ' ').trim();
        if (!body || !headline) return description;

        // Walk both strings, ignoring whitespace, so the parenthesis and
        // spacing drift between the title and the body does not end the match.
        var body_index = 0;
        var title_index = 0;
        var matched = 0;
        while (body_index < body.length && title_index < headline.length) {
            var body_char = body.charAt(body_index);
            var title_char = headline.charAt(title_index);
            if (/\s/.test(body_char)) { body_index++; continue; }
            if (/\s/.test(title_char)) { title_index++; continue; }
            if (body_char !== title_char) break;
            body_index++;
            title_index++;
            matched++;
        }

        var compact_title_length = headline.replace(/\s+/g, '').length;
        var is_repeated = matched >= 20 || (compact_title_length && matched >= compact_title_length * 0.8);
        if (!is_repeated) return description;

        var remainder = body.substr(body_index).replace(/^[\s\-\u2013\u2014|\u00b7:：,，。.、]+/, '').trim();
        if (remainder.length < 30) return false;

        return remainder;
    },

    get_content_preview_class: function () {
        if (!this.options.in_add_site_view) return '';
        var preference = NEWSBLUR.assets.preference('show_content_preview') || 'medium';
        return 'NB-content-preview-' + preference;
    },

    has_card_image: function () {
        return !!(this.show_image_preview() && this.model.image_url());
    },

    show_image_preview: function () {
        var show_image_preview = NEWSBLUR.assets.preference('image_preview');
        if (!show_image_preview || show_image_preview == "none") {
            return false;
        }

        // Always show image preview in add site view if preference is set
        if (this.options.in_add_site_view) {
            return !!this.model.image_url();
        }

        var story_layout = this.options.override_layout ||
            NEWSBLUR.assets.view_setting(NEWSBLUR.reader.active_feed, 'layout');
        var pane_anchor = this.options.override_layout ? "west" : NEWSBLUR.assets.preference('story_pane_anchor');
        if (_.contains(['list', 'grid', 'magazine'], story_layout)) return true;
        if (story_layout == 'split' && _.contains(['north', 'south'], pane_anchor)) return true;

        return !!this.model.image_url();
    },

    // ============
    // = Bindings =
    // ============

    color_feedbar: function () {
        var $inner = this.$st.find(".NB-storytitles-feed-border-inner");
        var $outer = this.$st.find(".NB-storytitles-feed-border-outer");
        var feed = NEWSBLUR.assets.get_feed(this.model.get('story_feed_id'));
        if (!feed) return;

        $inner.css('background-color', '#' + feed.get('favicon_fade'));
        $outer.css('background-color', '#' + feed.get('favicon_color'));
    },

    // story_title_view.js: hand the row its feed hue. modern.css turns that hue into a
    // colour for the caption, so a folder river shows at a glance which sources are in
    // the list, and the light and dark themes each keep the name readable.
    color_feed_name: function () {
        var feed = NEWSBLUR.assets.get_feed(this.model.get('story_feed_id'));
        if (!feed || !this.$st || !this.$st[0]) return;

        this.$st[0].style.setProperty('--nb-feed-hue', NEWSBLUR.utils.feed_hue(feed));
    },

    found_largest_image: function (image_url) {
        if (this.load_youtube_embeds()) {
            return;
        }

        this.$(".NB-storytitles-story-image").css({
            'background-image': "none, url(\'" + image_url + "\')",
            'display': 'block'
        });
    },

    watch_grid_image: function (index) {
        if (!index) index = 0;
        var self = this;
        if (!index && this.load_youtube_embeds()) {
            return;
        }
        var image_url = this.model.image_url(index);
        if (!image_url) {
            // console.log(["no more image urls", index, this.model.get('story_title').substr(0, 30)]);
            return;
        }
        var finished = false;
        var $img = $("<img>").attr({
            'referrerpolicy': 'no-referrer',
            'data-nb-story-hash': this.model.get('story_hash') || '',
            'data-nb-image-route': this.model.image_route_mode() || ''
        });
        var show = function () {
            if (finished) return true;
            if ($img[0].width > 60 && $img[0].height > 60) {
                finished = true;
                self.$(".NB-storytitles-story-image").css({
                    'background-image': "none, url(\'" + $img.attr('src') + "\')",
                    'display': 'block'
                });
                return true;
            }
            return false;
        };
        var advance = function () {
            if (finished) return;
            finished = true;
            self.watch_grid_image(index + 1);
        };
        // Publishers that guard hotlinks reject this probe as well, so a failed load
        // is retried through the image proxy (with the story context) before the
        // picture is given up on. Proxy-route feeds already hand us a proxy URL, and
        // unavailable routes hand us none, so this never tries the publisher first.
        $img.on('load', function () {
            if (show()) return;
            advance();
        });
        $img.on('error', function () {
            if (NEWSBLUR.handle_image_error) {
                NEWSBLUR.handle_image_error(this);
            } else {
                var src = $img.attr('src');
                if (!src || $img.attr('data-nb-image-proxy-tried')) return;
                if (!NEWSBLUR.image_should_proxy(src)) return;
                $img.attr('data-nb-image-proxy-tried', '1').attr(
                    'src', NEWSBLUR.image_proxy_url(src, self.model.get('story_hash'))
                );
            }
            if (finished) return;
            if ($img.attr('data-nb-image-failed') === '1') {
                advance();
            }
            // Otherwise the proxy retry is still loading; its load/error handler
            // decides whether to show it or move on to the next candidate.
        });
        $img.imagesLoaded(function () {
            if (show()) return;
            if (finished) return;
            if ($img.attr('data-nb-image-proxy-tried') && $img.attr('data-nb-image-failed') !== '1') return;
            advance();
        }).attr('src', image_url).each(function () {
            // fail-safe for cached images which sometimes don't trigger "load" events
            if (!this.complete) return;
            if (this.naturalWidth === 0) $(this).trigger('error');
            else $(this).trigger('load');
        });
    },

    select_regex: function (query, url) {
        if (url == null) {
            return;
        }
        var results = query.exec(url);
        if (results && results.length) {
            return results[1];
        } else {
            return;
        }
    },

    load_youtube_embeds: function () {
        var text = this.model.get('story_content');
        var g = /youtube\.com\/embed\/([A-Za-z0-9\-_]+)/gi;
        var f = /youtube\.com\/v\/([A-Za-z0-9\-_]+)/gi;
        var e = /ytimg\.com\/vi\/([A-Za-z0-9\-_]+)/gi;
        var d = /youtube\.com\/watch\?v=([A-Za-z0-9\-_]+)/gi;
        var i = this.select_regex(g, text) ||
            this.select_regex(f, text) ||
            this.select_regex(e, text) ||
            this.select_regex(d, text);
        if (i) {
            // this.$(".NB-storytitles-story-image").css({
            //     'display': 'block',
            //     'background-image': "url("+NEWSBLUR.Globals.MEDIA_URL+"img/reader/youtube_play.png), url(" + "https://img.youtube.com/vi/" + i + "/0.jpg" + ")"
            // });
            return true;
        }
    },

    toggle_classes: function () {
        if (!this.$st) return;
        var changes = this.model.changedAttributes();

        if (changes && _.all(_.keys(changes), function (change) {
            return _.contains(['intelligence', 'read_status', 'selected'], change);
        })) return;

        var story = this.model;
        var unread_view = NEWSBLUR.reader.get_unread_view_score();

        this.$st.toggleClass('NB-story-starred', !!story.get('starred'));
        this.$st.toggleClass('NB-story-shared', !!story.get('shared'));
        this.toggle_intelligence();
        this.render_intelligence();

        if (NEWSBLUR.assets.preference('show_tooltips')) {
            this.$('.NB-story-sentiment').tipsy({
                delayIn: 375,
                gravity: 's'
            });
        }
    },

    toggle_intelligence: function () {
        var score = this.model.score();
        this.$st.removeClass('NB-story-negative NB-story-neutral NB-story-postiive')
            .addClass('NB-story-' + this.model.score_name(score));
    },

    toggle_read_status: function (model, read_status, options) {
        options = options || {};
        this.$st.toggleClass('read', !!this.model.get('read_status'));
        if (this.options.is_grid) {
            var read_label = this.model.get('read_status') ? gettext('Mark as unread') : gettext('Mark as read');
            this.$('.NB-grid-card-read').attr({ title: read_label, 'aria-label': read_label });
        }

        if (options.error_marking_unread) {
            var pane_alignment = NEWSBLUR.assets.preference('story_pane_anchor');
            var $star = this.$('.NB-storytitles-sentiment');
            $star.stop().css('opacity', null);
            $star.attr({ 'title': options.message || gettext('Failed to mark as unread') });
            $star.tipsy({
                gravity: pane_alignment == 'north' ? 'nw' : 'sw',
                fade: true,
                trigger: 'manual',
                offsetOpposite: -1
            });
            var tipsy = $star.data('tipsy');
            _.defer(function () {
                tipsy.enable();
                tipsy.show();
                _.delay(function () {
                    if (tipsy.enabled) {
                        tipsy.hide();
                        tipsy.disable();
                    }
                }, 1800);
            });
        }
    },

    toggle_selected: function (model, selected, options) {
        var story_layout = this.options.override_layout ||
            NEWSBLUR.assets.view_setting(NEWSBLUR.reader.active_feed, 'layout');
        if (this.options.is_grid) {
            // Grid is a card-only surface. Selection belongs to the overlay
            // reader, never to an inline row or a spanning selected card.
            this.$el.removeClass('NB-selected');
            if (this.$st) this.$st.removeClass('NB-selected');
            this.destroy_inline_story_detail();
            this.render();
            this.$el.removeClass('NB-selected');
            if (this.$st) this.$st.removeClass('NB-selected');
            if (NEWSBLUR.reader && NEWSBLUR.reader.sync_mobile_story_chrome) {
                NEWSBLUR.reader.sync_mobile_story_chrome();
            }
            return;
        }

        this.mobile_card_height = selected && story_layout === 'magazine' && NEWSBLUR.reader.is_phone_width()
            ? this.el.getBoundingClientRect().height : 0;
        this.$st.toggleClass('NB-selected', !!this.model.get('selected'));
        this.$el.toggleClass('NB-selected', !!this.model.get('selected'));

        if (!!this.model.get('selected')) {
            if (_.contains(['list'], story_layout)) {
                this.render_inline_story_detail();
            } else if (_.contains(['magazine'], story_layout)) {
                this.render_magazine_story_detail();
            } else {
                this.destroy_inline_story_detail();
            }
            // NEWSBLUR.app.story_titles.scroll_to_selected_story(this.model, options);
        } else {
            this.destroy_inline_story_detail();
            if (!(options && options.mobile_return) && _.contains(['list', 'magazine'], story_layout)) {
                NEWSBLUR.app.story_titles.scroll_to_selected_story(this.model, {force: true, scroll_up_only: true});
            }
        }
        if (NEWSBLUR.reader && NEWSBLUR.reader.sync_mobile_story_chrome) {
            NEWSBLUR.reader.sync_mobile_story_chrome();
        } else if (NEWSBLUR.reader && NEWSBLUR.reader.set_mobile_story_chrome) {
            NEWSBLUR.reader.set_mobile_story_chrome(
                !!this.model.get('selected') && _.contains(['list', 'magazine'], story_layout)
            );
        }
    },

    toggle_starred: function () {
        var story_titles_visible = _.contains(['split', 'full'], this.options.override_layout ||
            NEWSBLUR.assets.view_setting(NEWSBLUR.reader.active_feed, 'layout'));
        var pane_alignment = NEWSBLUR.assets.preference('story_pane_anchor');
        var $star = this.$('.NB-storytitles-star');

        if (story_titles_visible) {
            NEWSBLUR.app.story_titles.scroll_to_selected_story(this.model);
        }

        if (this.model.get('starred')) {
            $star.attr({ 'title': gettext('Saved!') });
            $star.tipsy({
                gravity: pane_alignment == 'north' ? 'nw' : 'sw',
                fade: true,
                trigger: 'manual',
                offsetOpposite: -1
            });
            var tipsy = $star.data('tipsy');
            _.defer(function () {
                tipsy.enable();
                tipsy.show();
            });

            $star.animate({
                'opacity': 1
            }, {
                'duration': 850,
                'queue': false,
                'complete': function () {
                    if (tipsy.enabled) {
                        tipsy.hide();
                        tipsy.disable();
                    }
                }
            });
        } else {
            this.$st.one('mouseout', _.bind(function () {
                this.$st.removeClass('NB-unstarred');
            }, this));
            $star.attr({ 'title': gettext('Removed') });

            $star.tipsy({
                gravity: pane_alignment == 'north' ? 'nw' : 'sw',
                fade: true,
                trigger: 'manual',
                offsetOpposite: -1
            });
            var tipsy = $star.data('tipsy');
            tipsy.enable();
            tipsy.show();

            _.delay(function () {
                if (tipsy.enabled) {
                    tipsy.hide();
                    tipsy.disable();
                }
            }, 850);

        }
    },

    // ==========
    // = Events =
    // ==========

    // grid_reader_view.js: a grid card opens the in-page article overlay instead
    // of selecting the story, so quick actions never leave the grid. Cmd/Ctrl
    // and middle clicks keep the browser's own new-tab behaviour.
    click_card: function (e) {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.which === 2) return;
        if ($(e.target).closest('.NB-grid-card-actions, .NB-fulltext-select-wrap, .NB-story-manage-icon, .NB-storytitles-star, .NB-storytitles-sentiment').length) {
            return;
        }
        // Grid cards always open the overlay; even a previously selected story
        // still renders as a card (R26-GRID-PURE).
        if (!$(e.target).closest('.NB-grid-card').length) return this.select_story(e);
        e.preventDefault();
        e.stopPropagation();
        // grid_reader_view.js: recreate the overlay if it is ever missing, so a
        // card click can never fall back to the reading pane.
        if (!NEWSBLUR.app.grid_reader) {
            NEWSBLUR.app.grid_reader = new NEWSBLUR.Views.GridReaderView();
            $('body').append(NEWSBLUR.app.grid_reader.el);
        }
        NEWSBLUR.app.grid_reader.open(this.model, this);
    },

    click_save: function (e) {
        e.preventDefault();
        e.stopPropagation();
        this.model.toggle_starred();
    },

    click_read: function (e) {
        e.preventDefault();
        e.stopPropagation();
        if (this.model.get('read_status')) {
            NEWSBLUR.assets.stories.mark_unread(this.model);
        } else {
            NEWSBLUR.assets.stories.mark_read(this.model, { skip_delay: true });
        }
    },

    click_train: function (e) {
        e.preventDefault();
        e.stopPropagation();
        NEWSBLUR.reader.open_story_trainer(this.model.id, this.model.get('story_feed_id'));
    },

    click_more: function (e) {
        this.show_manage_menu(e);
    },

    select_story: function (e) {
        if (NEWSBLUR.hotkeys.shift) return;

        e.preventDefault();
        e.stopPropagation();
        if (e.which == 1 && $('.NB-menu-manage-container:visible').length) return;

        if (this.options.on_dashboard) {
            console.log(['clicked story on dashboard', this.model]);
            this.options.on_dashboard.open_story(this.model);
            return;
        } else if (this.options.on_discover_feed) {
            console.log(['clicked story in discover feed', this.model, this.options.on_discover_feed, this.options.in_popover]);
            var is_subscribed = this.options.on_discover_feed.feed && this.options.on_discover_feed.feed.is_subscribed();
            if (is_subscribed) {
                NEWSBLUR.reader.open_feed(this.model.get('story_feed_id'), {
                    'story_id': this.model.get('story_hash')
                });
            } else {
                NEWSBLUR.reader.load_feed_in_tryfeed_view(this.model.get('story_feed_id'), {
                    'feed': this.options.on_discover_feed.feed,
                    'select_story_in_feed': this.model.get('story_hash')
                });
            }
            if (this.options.in_popover && this.options.in_popover.close) {
                this.options.in_popover.close();
            }
        } else if (this.options.on_discover_story) {
            console.log(['clicked story in discover stories', this.model, this.options.on_discover_story, this.options.in_popover]);
            var is_subscribed = NEWSBLUR.assets.get_feed(this.model.get('story_feed_id'));
            if (is_subscribed) {
                if (NEWSBLUR.reader.active_feed == this.model.get('story_feed_id')) {
                    NEWSBLUR.reader.select_story_in_feed({
                        'story_id': this.model.get('story_hash'),
                        'story_title': this.model.get('story_title')
                    });
                } else {
                    NEWSBLUR.reader.open_feed(this.model.get('story_feed_id'), {
                        'story_id': this.model.get('story_hash'),
                        'story_title': this.model.get('story_title')
                    });
                }
            } else {
                NEWSBLUR.reader.load_feed_in_tryfeed_view(this.model.get('story_feed_id'), {
                    'feed': this.options.on_discover_story.feed,
                    'select_story_in_feed': this.model.get('story_hash'),
                    'story_title': this.model.get('story_title')
                });
            }
            if (this.options.in_popover && this.options.in_popover.close) {
                this.options.in_popover.close();
            }
        } else if (this.options.on_popular_feed) {
            var feed = this.options.on_popular_feed.get("feed");
            var is_subscribed = NEWSBLUR.assets.get_feed(this.model.get('story_feed_id'));
            if (is_subscribed) {
                NEWSBLUR.reader.open_feed(this.model.get('story_feed_id'), {
                    'story_id': this.model.get('story_hash'),
                    'story_title': this.model.get('story_title')
                });
            } else {
                NEWSBLUR.reader.load_feed_in_tryfeed_view(this.model.get('story_feed_id'), {
                    'feed': feed,
                    'select_story_in_feed': this.model.get('story_hash'),
                    'story_title': this.model.get('story_title')
                });
            }
            if (this.options.in_add_site_view) {
                $.modal.close();
            }
            return;
        }

        if (_.contains(['list', 'grid', 'magazine'], this.options.override_layout ||
            NEWSBLUR.assets.view_setting(NEWSBLUR.reader.active_feed, 'layout')) &&
            this.model.get('selected')) {
            this.collapse_story();
        } else {
            this.model.set('selected', true, { 'click_on_story_title': true });
        }

        if (NEWSBLUR.hotkeys.command) {
            this.model.open_story_in_new_tab(true);
        }
    },

    show_manage_menu_rightclick: function (e) {
        if (!NEWSBLUR.assets.preference('show_contextmenus')) return;

        return this.show_manage_menu(e);
    },

    show_manage_menu: function (e) {
        e.preventDefault();
        e.stopPropagation();
        if (this.options.on_dashboard || this.options.on_discover_feed || this.options.on_discover_story) {
            return this.select_story(e);
        }
        NEWSBLUR.reader.show_manage_menu('story', this.$st, {
            story_id: this.model.id,
            feed_id: this.model.get('story_feed_id'),
            rightclick: e.which >= 2
        });
        return false;
    },

    mouseenter_manage_icon: function () {
        var menu_height = 270;
        // console.log(["mouseenter_manage_icon", this.$el.offset().top, $(window).height(), menu_height]);
        if (this.$el.offset().top > $(window).height() - menu_height) {
            this.$st.addClass('NB-hover-inverse');
        }
    },

    mouseleave_manage_icon: function () {
        this.$st.removeClass('NB-hover-inverse');
    },

    open_story_in_story_view: function (e) {
        e.preventDefault();
        e.stopPropagation();
        if (this.options.on_dashboard || this.options.on_discover_feed || this.options.on_discover_story) {
            return this.select_story(e);
        }

        NEWSBLUR.app.story_tab_view.prepare_story(this.model, true);
        NEWSBLUR.app.story_tab_view.open_story(this.model);
        return false;
    },

    switch_story_view: function (story, selected, options) {
        // console.log(['switch_story_view title', story, selected, options]);
        if (selected && !options.selected_by_scrolling) {
            var story_view = NEWSBLUR.assets.view_setting(story.get('story_feed_id'), 'view');
            if (story_view != NEWSBLUR.reader.story_view) {
                console.log(['story title, switch story view', NEWSBLUR.reader.story_view]);
                NEWSBLUR.reader.set_correct_story_view_for_feed();
                NEWSBLUR.reader.switch_to_correct_view();
                NEWSBLUR.reader.switch_taskbar_view();
            }
        }
    }

});
