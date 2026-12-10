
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

// ==========================================
// = Saved searches (media/js/newsblur/views/saved_searches_view.js) =
// ==========================================

// A saved search is a named query from the toolbar. Running one reuses the
// toolbar search path, so the reader behaves exactly as if the reader had typed
// the query: flags.search feeds reset_feed and the story titles keep showing it.
NEWSBLUR.Views.SavedSearches = Backbone.View.extend({

    el: '#NB-saved-searches',

    events: {
        'click .NB-saved-searches-row': 'open_search',
        'click .NB-saved-searches-delete': 'delete_search',
        'click .NB-saved-searches-toggle': 'toggle_topic',
        'click .NB-saved-searches-edit': 'edit_topic',
        'click .NB-saved-searches-topic': 'open_topic_editor',
        'click .NB-events-browse': 'open_events',
        'click .NB-ai-ask': 'open_ask',
        'click .NB-saved-searches-save': 'save_current_search'
    },

    initialize: function () {
        _.bindAll(this, 'load', 'render', 'open_search', 'delete_search',
                  'save_current_search', 'sync_save_button');

        this.searches = [];
        this.load();

        if (NEWSBLUR.reader) {
            this.listenTo(NEWSBLUR.reader, 'change:active_feed', this.sync_save_button);
        }
    },

    load: function () {
        $.get(NEWSBLUR.URLs['load-saved-searches'], _.bind(function (data) {
            this.searches = (data && data.searches) || [];
            this.render();
        }, this));
    },

    render: function () {
        var $list = this.$('.NB-saved-searches-list');
        var html = '';

        _.each(this.searches, function (search) {
            var isTopic = search.kind === 'topic';
            html += '<li class="NB-saved-searches-row' + (isTopic ? ' NB-saved-searches-topic-row' : '') +
                (isTopic && !search.active ? ' NB-saved-searches-inactive' : '') +
                '" data-id="' + search.id + '" data-kind="' + _.escape(search.kind || 'search') + '">' +
                '<span class="NB-saved-searches-name" dir="auto">' +
                (isTopic ? '<span class="NB-saved-searches-badge">' + _.escape(gettext('Topic')) + '</span>' : '') +
                _.escape(search.name) + '</span>' +
                '<span class="NB-saved-searches-query" dir="auto">' + _.escape(search.query) + '</span>' +
                (isTopic ? '<button type="button" class="NB-saved-searches-edit" data-id="' + search.id +
                    '" title="' + _.escape(gettext('Edit topic')) + '">&#9998;</button>' : '') +
                (isTopic ? '<button type="button" class="NB-saved-searches-toggle" data-id="' + search.id +
                    '" data-active="' + (search.active ? '1' : '0') + '" title="' +
                    _.escape(gettext(search.active ? 'Pause topic' : 'Resume topic')) + '">' +
                    (search.active ? '&#10074;&#10074;' : '&#9654;') + '</button>' : '') +
                '<button type="button" class="NB-saved-searches-delete" data-id="' + search.id + '" ' +
                'title="' + _.escape(gettext('Delete')) + '" aria-label="' + _.escape(gettext('Delete')) + '">' +
                '&times;</button></li>';
        });

        $list.html(html);
        // Keep the header visible when there are no saved searches: it holds the
        // Topic and Events entry points, which must work for a new reader.
        $list.toggleClass('NB-hidden', !this.searches.length);
        this.sync_save_button();
    },

    // The Save button only makes sense while a search is running; the query it
    // stores is whatever the toolbar put in flags.search.
    sync_save_button: function () {
        var flags = (NEWSBLUR.reader && NEWSBLUR.reader.flags) || {};
        var query = (flags.search || '').trim();

        this.$('.NB-saved-searches-save').toggleClass('NB-hidden', !query);
    },

    save_current_search: function (e) {
        e.preventDefault();
        e.stopPropagation();

        var flags = (NEWSBLUR.reader && NEWSBLUR.reader.flags) || {};
        var query = (flags.search || '').trim();
        var name;

        if (!query) return;

        name = window.prompt(gettext('Name this search'), query);

        if (!name) return;

        $.post(NEWSBLUR.URLs['save-saved-search'], { name: name, query: query }, _.bind(function (data) {
            if (data && data.code === 0) {
                this.load();
            } else if (data && data.message) {
                NEWSBLUR.utils.show_message(data.message);
            }
        }, this));
    },

    open_search: function (e) {
        var id = parseInt($(e.currentTarget).attr('data-id'), 10);
        var search = _.find(this.searches, function (item) { return item.id === id; });
        var feed;

        if (!search) return;
        if ($(e.target).is('.NB-saved-searches-delete') || $(e.target).is('.NB-saved-searches-toggle') ||
                $(e.target).is('.NB-saved-searches-edit')) return;
        if (search.kind === 'topic') {
            NEWSBLUR.Views.TopicDialog.open_results(search.id);
            return;
        }

        feed = (NEWSBLUR.reader && NEWSBLUR.reader.active_feed) || 'river:everything';

        NEWSBLUR.reader.flags.searching = true;
        NEWSBLUR.reader.flags.search = search.query;
        NEWSBLUR.reader.open_feed(feed, { search: search.query });
        NEWSBLUR.app.toolbar.sync_search_state();
    },

    open_events: function (e) {
        e.preventDefault();
        e.stopPropagation();
        NEWSBLUR.Views.EventBrowser.open();
    },

    open_topic_editor: function (e) {
        e.preventDefault();
        e.stopPropagation();
        NEWSBLUR.Views.TopicDialog.open_editor();
    },

    open_ask: function (e) {
        e.preventDefault();
        e.stopPropagation();
        NEWSBLUR.Views.AskDialog.open();
    },

    edit_topic: function (e) {
        e.preventDefault();
        e.stopPropagation();
        var id = parseInt($(e.currentTarget).attr('data-id'), 10);
        var topic = _.find(this.searches, function (item) { return item.id === id; });
        if (topic) NEWSBLUR.Views.TopicDialog.open_editor(topic);
    },

    toggle_topic: function (e) {
        e.preventDefault();
        e.stopPropagation();
        var $button = $(e.currentTarget);
        var active = $button.attr('data-active') === '1' ? '0' : '1';
        $.post(NEWSBLUR.URLs['toggle-saved-search'], {
            id: $button.attr('data-id'), active: active
        }, _.bind(function (data) {
            if (data && data.code === 0) this.load();
        }, this));
    },

    delete_search: function (e) {
        e.preventDefault();
        e.stopPropagation();

        var id = parseInt($(e.currentTarget).attr('data-id'), 10);

        $.post(NEWSBLUR.URLs['delete-saved-search'], { id: id }, _.bind(function () {
            this.searches = _.reject(this.searches, function (item) { return item.id === id; });
            this.render();
        }, this));
    }
});


// ==========================================
// = Topic editor and results (saved_searches_view.js) =
// ==========================================

// A topic is a SavedSearch with kind=topic: keywords, optional exclusions, a
// subscription scope, and a bounded date range. Results are computed on demand;
// no per-topic Celery task or copied article body is created.
NEWSBLUR.Views.TopicDialog = {

    dialog: null,

    open_editor: function (topic) {
        if ($('.NB-topic-dialog').length) return;
        var html = this.editor_template(topic);
        $.modal(html, {
            minWidth: 520,
            maxWidth: 520,
            overlayClose: true,
            onOpen: function (dialog) {
                dialog.container.addClass('NB-modal');
                $(dialog.overlay[0]).show();
                $(dialog.container[0]).show();
                $(dialog.data[0]).show();
                NEWSBLUR.Views.TopicDialog.dialog = dialog;
                NEWSBLUR.Views.TopicDialog.bind_editor(dialog, topic);
                _.defer(function () { $.modal.resize(); });
            }
        });
    },

    editor_template: function (topic) {
        var parts = this.split_query(topic && topic.query);
        var scope = (topic && topic.scope) || 'all';
        var feeds = NEWSBLUR.assets.feeds.map(function (feed) {
            return { id: feed.id, title: feed.get('feed_title') || String(feed.id) };
        });
        var selected = {};
        _.each((topic && topic.feed_ids) || [], function (id) { selected[id] = true; });
        var feed_options = _.map(feeds, function (feed) {
            return '<option value="' + feed.id + '"' + (selected[feed.id] ? ' selected' : '') + '>' +
                _.escape(feed.title) + '</option>';
        }).join('');
        var ranges = [['24h', 'Last 24 hours'], ['72h', 'Last 72 hours'], ['week', 'Last week'], ['month', 'Last month']];
        var range_options = _.map(ranges, function (item) {
            return '<option value="' + item[0] + '"' + (parts.range === item[0] ? ' selected' : '') + '>' +
                _.escape(gettext(item[1])) + '</option>';
        }).join('');

        return '' +
            '<div class="NB-topic-dialog">' +
            '  <h2 class="NB-topic-title">' + _.escape(gettext(topic ? 'Edit topic' : 'Track a topic')) + '</h2>' +
            '  <p class="NB-topic-hint">' + _.escape(gettext('A topic re-runs a saved query over the feeds you choose. It stays private unless you explicitly share it.')) + '</p>' +
            '  <label class="NB-topic-label">' + _.escape(gettext('Name')) + '</label>' +
            '  <input class="NB-topic-name" type="text" maxlength="128" value="' + _.escape((topic && topic.name) || '') + '" />' +
            '  <label class="NB-topic-label">' + _.escape(gettext('Keywords')) + '</label>' +
            '  <input class="NB-topic-include" type="text" maxlength="512" value="' + _.escape(parts.include) + '" placeholder="' + _.escape(gettext('e.g. OpenAI GPT-5')) + '" />' +
            '  <label class="NB-topic-label">' + _.escape(gettext('Exclude')) + '</label>' +
            '  <input class="NB-topic-exclude" type="text" maxlength="256" value="' + _.escape(parts.exclude) + '" placeholder="' + _.escape(gettext('e.g. giveaway')) + '" />' +
            '  <div class="NB-topic-row">' +
            '    <div><label class="NB-topic-label">' + _.escape(gettext('Scope')) + '</label>' +
            '      <select class="NB-topic-scope">' +
            '        <option value="all"' + (scope === 'all' ? ' selected' : '') + '>' + _.escape(gettext('All subscriptions')) + '</option>' +
            '        <option value="feeds"' + (scope === 'feeds' ? ' selected' : '') + '>' + _.escape(gettext('Selected feeds')) + '</option>' +
            '        <option value="folder"' + (scope === 'folder' ? ' selected' : '') + '>' + _.escape(gettext('A folder')) + '</option>' +
            '      </select></div>' +
            '    <div><label class="NB-topic-label">' + _.escape(gettext('Time range')) + '</label>' +
            '      <select class="NB-topic-range">' + range_options + '</select></div>' +
            '  </div>' +
            '  <div class="NB-topic-feeds-wrap NB-hidden"><label class="NB-topic-label">' + _.escape(gettext('Feeds')) + '</label>' +
            '    <select class="NB-topic-feeds" multiple size="5">' + feed_options + '</select></div>' +
            '  <div class="NB-topic-folder-wrap NB-hidden"><label class="NB-topic-label">' + _.escape(gettext('Folder')) + '</label>' +
            '    <input class="NB-topic-folder" type="text" maxlength="128" value="' + _.escape((topic && topic.folder) || '') + '" /></div>' +
            '  <div class="NB-topic-actions">' +
            '    <button type="button" class="NB-modal-submit-button NB-modal-submit-grey NB-topic-cancel">' + _.escape(gettext('Cancel')) + '</button>' +
            '    <button type="button" class="NB-modal-submit-button NB-modal-submit-green NB-topic-save">' + _.escape(gettext('Save topic')) + '</button>' +
            '  </div>' +
            '  <div class="NB-topic-error"></div>' +
            '</div>';
    },

    bind_editor: function (dialog, topic) {
        var self = this;
        var $dialog = $(dialog.data[0]);
        var sync = function () {
            var scope = $dialog.find('.NB-topic-scope').val();
            $dialog.find('.NB-topic-feeds-wrap').toggleClass('NB-hidden', scope !== 'feeds');
            $dialog.find('.NB-topic-folder-wrap').toggleClass('NB-hidden', scope !== 'folder');
        };
        $dialog.on('change', '.NB-topic-scope', sync);
        $dialog.on('click', '.NB-topic-cancel', function () { $.modal.close(); });
        $dialog.on('click', '.NB-topic-save', function () {
            var name = ($dialog.find('.NB-topic-name').val() || '').trim();
            var include = ($dialog.find('.NB-topic-include').val() || '').trim();
            var exclude = ($dialog.find('.NB-topic-exclude').val() || '').trim();
            var scope = $dialog.find('.NB-topic-scope').val();
            var range = $dialog.find('.NB-topic-range').val();
            var feed_ids = $dialog.find('.NB-topic-feeds').val() || [];
            var folder = ($dialog.find('.NB-topic-folder').val() || '').trim();
            var query;
            if (!name || !include) {
                $dialog.find('.NB-topic-error').text(gettext('A topic needs a name and keywords.'));
                return;
            }
            query = include;
            if (exclude) query += ' ' + _.map(exclude.split(/\s+/), function (word) { return '-' + word; }).join(' ');
            query += ' date:' + range;
            $.post(NEWSBLUR.URLs['save-saved-search'], {
                id: topic && topic.id ? topic.id : '',
                name: name, query: query, kind: 'topic', scope: scope,
                feed_ids: feed_ids, folder: folder, active: '1'
            }, function (data) {
                if (data && data.code === 0) {
                    $.modal.close();
                    if (NEWSBLUR.app.saved_searches) NEWSBLUR.app.saved_searches.load();
                } else {
                    $dialog.find('.NB-topic-error').text((data && data.message) || gettext('Could not save the topic.'));
                }
            });
        });
        sync();
    },

    split_query: function (query) {
        var include = [], exclude = [], range = '72h';
        _.each(String(query || '').match(/(?:[^\s"]+|"[^"]*")+/g) || [], function (token) {
            if (token.indexOf('date:') === 0) range = token.slice(5);
            else if (token.charAt(0) === '-') exclude.push(token.slice(1));
            else include.push(token);
        });
        return { include: include.join(' '), exclude: exclude.join(' '), range: range };
    },

    open_results: function (id) {
        var self = this;
        if ($('.NB-topic-results-dialog').length) return;
        var html = '<div class="NB-topic-results-dialog">' +
            '<h2 class="NB-topic-title">' + _.escape(gettext('Topic results')) + '</h2>' +
            '<div class="NB-topic-results-body">' + _.escape(gettext('Loading…')) + '</div>' +
            '<div class="NB-topic-actions"><button type="button" class="NB-modal-submit-button NB-modal-submit-grey NB-topic-close">' +
            _.escape(gettext('Close')) + '</button></div></div>';
        $.modal(html, {
            minWidth: 620, maxWidth: 620, overlayClose: true,
            onOpen: function (dialog) {
                dialog.container.addClass('NB-modal');
                $(dialog.overlay[0]).show();
                $(dialog.container[0]).show();
                $(dialog.data[0]).show();
                $(dialog.data[0]).on('click', '.NB-topic-close', function () { $.modal.close(); });
                _.defer(function () { $.modal.resize(); });
            }
        });
        $.get(NEWSBLUR.URLs['saved-search-results'], { id: id }, function (data) {
            var $body = $('.NB-topic-results-body');
            if (!data || data.code !== 0) {
                $body.text(gettext('Could not load this topic.'));
                return;
            }
            $body.empty();
            $body.append($('<div class="NB-topic-results-meta"></div>').text(
                interpolate(gettext('%(count)s matching stories · updated %(updated)s'), {
                    count: data.stories.length, updated: (data.topic.updated || '').slice(0, 16).replace('T', ' ')
                }, true)
            ));
            var $ai = $('<button type="button" class="NB-topic-ai"></button>')
                .text(gettext('Generate AI brief'))
                .on('click', function () {
                    var $button = $(this).prop('disabled', true);
                    $body.find('.NB-topic-ai-result').remove();
                    $.ajax({
                        url: NEWSBLUR.URLs['ai-scope-digest'],
                        type: 'POST',
                        dataType: 'json',
                        contentType: 'application/json',
                        headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
                        data: JSON.stringify({kind: 'topic', topic_id: data.topic.id})
                    }).done(function (result) {
                        $button.prop('disabled', false);
                        var $result = $('<div class="NB-topic-ai-result"></div>');
                        $body.prepend($result);
                        $body.scrollTop(0);
                        render_scope_digest($result, result);
                        $(window).trigger('resize.simplemodal');
                        window.poll_scope_digest($result, result);
                    }).fail(function () {
                        $button.prop('disabled', false);
                        $body.append($('<div class="NB-topic-ai-result"></div>').text(gettext('Could not generate a brief.')));
                    });
                });
            $body.append($ai);
            $body.append(
                $('<button type="button" class="NB-topic-ask"></button>')
                    .text(gettext('Ask about this topic'))
                    .on('click', function () {
                        NEWSBLUR.Views.AskDialog.open({kind: 'topic', topic_id: data.topic.id});
                    })
            );
            var $share = $('<button type="button" class="NB-topic-share"></button>')
                .text(gettext(data.topic.shared ? 'Copy shared link' : 'Share topic'))
                .attr('data-id', data.topic.id);
            $body.append($share);
            if (data.topic.shared) {
                $body.append($('<button type="button" class="NB-topic-revoke"></button>')
                    .text(gettext('Stop sharing'))
                    .attr('data-id', data.topic.id));
            }
            if (!data.stories.length) {
                $body.append($('<div class="NB-topic-empty"></div>').text(gettext('No matching stories yet.')));
                return;
            }
            $body.off('click.topic-share').on('click.topic-share', '.NB-topic-share', function () {
                $.post(NEWSBLUR.URLs['share-saved-search'], {id: $(this).attr('data-id')}, function (shared) {
                    if (shared && shared.url) window.prompt(gettext('Anyone with this link can read the topic results.'), shared.url);
                    $.modal.close();
                    _.delay(function () { self.open_results(id); }, 100);
                });
            });
            $body.off('click.topic-revoke').on('click.topic-revoke', '.NB-topic-revoke', function () {
                $.post(NEWSBLUR.URLs['revoke-saved-search'], {id: $(this).attr('data-id')}, function (revoked) {
                    if (revoked && revoked.code === 0) {
                        $.modal.close();
                        _.delay(function () { self.open_results(id); }, 100);
                    }
                });
            });
            var $list = $('<ul class="NB-topic-results-list"></ul>');
            _.each(data.stories, function (story) {
                var $item = $('<li></li>');
                var $link = $('<a target="_blank" rel="noopener noreferrer"></a>')
                    .attr('href', story.story_permalink || '#')
                    .text(story.story_title || gettext('Untitled'));
                if (!story.story_permalink) $link.removeAttr('href');
                $item.append($link);
                if (story.event) {
                    $item.append($('<span class="NB-topic-event"></span>').text(
                        interpolate(gettext('%(count)s reports · %(sources)s sources'), {
                            count: story.event.story_count, sources: story.event.source_count
                        }, true)
                    ));
                }
                $list.append($item);
            });
            $body.append($list);
        }).fail(function () {
            $('.NB-topic-results-body').text(gettext('Could not load this topic.'));
        });
    }
};


// ==========================================
// = Event browser (saved_searches_view.js) =
// ==========================================

// A bounded list of multi-source events. Counts come from the server, already
// filtered to the reader's subscriptions; opening one reuses the same cluster
// endpoint as the per-story panel.
NEWSBLUR.Views.EventBrowser = {

    dialog: null,
    hours: 72,

    open: function () {
        if ($('.NB-event-browser').length) return;
        var html = '' +
            '<div class="NB-event-browser">' +
            '  <h2 class="NB-topic-title">' + _.escape(gettext('Recent events')) + '</h2>' +
            '  <div class="NB-event-browser-range">' +
            '    <button type="button" data-hours="24">' + _.escape(gettext('24 hours')) + '</button>' +
            '    <button type="button" data-hours="72" class="NB-active">' + _.escape(gettext('72 hours')) + '</button>' +
            '  </div>' +
            '  <div class="NB-event-browser-list">' + _.escape(gettext('Loading…')) + '</div>' +
            '  <div class="NB-topic-actions"><button type="button" class="NB-modal-submit-button NB-modal-submit-grey NB-event-close">' +
            _.escape(gettext('Close')) + '</button></div>' +
            '</div>';
        $.modal(html, {
            minWidth: 620, maxWidth: 620, overlayClose: true,
            onOpen: function (dialog) {
                dialog.container.addClass('NB-modal');
                $(dialog.overlay[0]).show();
                $(dialog.container[0]).show();
                $(dialog.data[0]).show();
                NEWSBLUR.Views.EventBrowser.dialog = dialog;
                $(dialog.data[0]).on('click', '.NB-event-close', function () { $.modal.close(); });
                $(dialog.data[0]).on('click', '.NB-event-browser-range button', function () {
                    NEWSBLUR.Views.EventBrowser.hours = parseInt($(this).attr('data-hours'), 10);
                    $(this).addClass('NB-active').siblings().removeClass('NB-active');
                    NEWSBLUR.Views.EventBrowser.load();
                });
                _.defer(function () { $.modal.resize(); });
                NEWSBLUR.Views.EventBrowser.load();
            }
        });
    },

    load: function () {
        var self = this;
        $.get(NEWSBLUR.URLs['event-clusters'], { hours: this.hours, limit: 20 }, function (data) {
            var $list = $('.NB-event-browser-list');
            var clusters = (data && data.clusters) || [];
            $list.empty();
            if (!clusters.length) {
                $list.append($('<div class="NB-topic-empty"></div>').text(gettext('No multi-source events in this range.')));
                return;
            }
            var $ul = $('<ul class="NB-event-browser-items"></ul>');
            _.each(clusters, function (cluster) {
                var story = cluster.representative || {};
                var $item = $('<li class="NB-event-browser-item"></li>');
                var $title = $('<a target="_blank" rel="noopener noreferrer"></a>')
                    .attr('href', story.story_permalink || '#')
                    .text(story.story_title || gettext('Untitled'));
                if (!story.story_permalink) $title.removeAttr('href');
                $item.append($title);
                $item.append($('<span class="NB-event-browser-counts"></span>').text(
                    interpolate(gettext('%(count)s reports · %(sources)s sources'), {
                        count: cluster.story_count, sources: cluster.source_count
                    }, true)
                ));
                $item.on('click', function (e) {
                    if ($(e.target).is('a')) return;
                    self.open_cluster(cluster.id, story.story_hash);
                });
                $ul.append($item);
            });
            $list.append($ul);
        }).fail(function () {
            $('.NB-event-browser-list').text(gettext('Could not load events.'));
        });
    },

    open_cluster: function (clusterId, storyHash) {
        var self = this;
        $.get(NEWSBLUR.URLs['event-cluster'].replace('{story_hash}', encodeURIComponent(storyHash)), function (data) {
            var cluster = data && data.cluster;
            var $list = $('.NB-event-browser-list');
            $list.empty();
            $list.append($('<button type="button" class="NB-event-back"></button>')
                .text(gettext('Back to events'))
                .on('click', function () { self.load(); }));
            if (!cluster) {
                $list.append($('<div class="NB-topic-empty"></div>').text(gettext('No other reports yet.')));
                return;
            }
            $list.append($('<div class="NB-event-browser-counts"></div>').text(
                interpolate(gettext('%(count)s reports · %(sources)s sources'), {
                    count: cluster.story_count, sources: cluster.source_count
                }, true)
            ));
            var $ul = $('<ul class="NB-event-browser-members"></ul>');
            _.each(cluster.members || [], function (story) {
                var $item = $('<li></li>');
                var $link = $('<a target="_blank" rel="noopener noreferrer"></a>')
                    .attr('href', story.story_permalink || '#')
                    .text(story.story_title || gettext('Untitled'));
                if (!story.story_permalink) $link.removeAttr('href');
                $item.append($link).append($('<span></span>').text(story.feed_title || ''));
                $ul.append($item);
            });
            $list.append($ul);
        });
    }
};


// ==========================================
// = Subscription Q&A (saved_searches_view.js) =
// ==========================================

NEWSBLUR.Views.AskDialog = {

    scope_options: function () {
        var options = [{value: 'all', label: gettext('All subscriptions')}];
        var feed = NEWSBLUR.reader && NEWSBLUR.reader.active_feed;
        if (feed && /^\d+$/.test(String(feed))) {
            options.push({value: 'feed:' + feed, label: gettext('Current feed')});
        }
        var folder = NEWSBLUR.reader && NEWSBLUR.reader.active_folder;
        if (folder && folder.id) {
            options.push({value: 'folder:' + folder.id, label: gettext('Current folder')});
        }
        return options;
    },

    scope_from_value: function (value) {
        var parts = String(value || 'all').split(':');
        if (parts[0] === 'feed' && parts[1]) return {kind: 'feed', feed_id: parseInt(parts[1], 10)};
        if (parts[0] === 'folder' && parts[1]) return {kind: 'folder', folder: parts.slice(1).join(':')};
        if (parts[0] === 'topic' && parts[1]) return {kind: 'topic', topic_id: parseInt(parts[1], 10)};
        if (parts[0] === 'event' && parts[1]) return {kind: 'event', story_hash: parts.slice(1).join(':')};
        return {kind: 'all'};
    },

    open: function (initial_scope) {
        if ($('.NB-ask-dialog').length) return;
        var options = this.scope_options();
        var selected = 'all';
        if (initial_scope && initial_scope.kind === 'topic') {
            selected = 'topic:' + initial_scope.topic_id;
            options.push({value: selected, label: gettext('Current topic')});
        } else if (initial_scope && initial_scope.kind === 'event') {
            selected = 'event:' + initial_scope.story_hash;
            options.push({value: selected, label: gettext('Current event')});
        }
        var scope_html = '';
        _.each(options, function (option) {
            scope_html += '<option value="' + _.escape(option.value) + '"' +
                (option.value === selected ? ' selected' : '') + '>' +
                _.escape(option.label) + '</option>';
        });
        var html = '' +
            '<div class="NB-ask-dialog">' +
            '  <h2 class="NB-ask-title">' + _.escape(gettext('Ask your subscriptions')) + '</h2>' +
            '  <p class="NB-ask-hint">' + _.escape(gettext('Answers use only the stories in the selected time range and include source links. The model never sees your whole library.')) + '</p>' +
            '  <textarea class="NB-ask-question" maxlength="500" rows="4" placeholder="' + _.escape(gettext('What changed this week?')) + '"></textarea>' +
            '  <div class="NB-ask-row"><label>' + _.escape(gettext('Scope')) +
            '    <select class="NB-ask-scope">' + scope_html + '</select></label>' +
            '    <label>' + _.escape(gettext('Time range')) +
            '    <select class="NB-ask-hours"><option value="24">24h</option><option value="72" selected>72h</option><option value="168">7d</option></select></label>' +
            '    <button type="button" class="NB-modal-submit-button NB-modal-submit-green NB-ask-submit">' + _.escape(gettext('Ask')) + '</button>' +
            '  </div>' +
            '  <div class="NB-ask-result"></div>' +
            '</div>';
        $.modal(html, {
            minWidth: 560, maxWidth: 640, overlayClose: true,
            onOpen: function (dialog) {
                dialog.container.addClass('NB-modal');
                $(dialog.overlay[0]).show();
                $(dialog.container[0]).show();
                $(dialog.data[0]).show();
                NEWSBLUR.Views.AskDialog.bind(dialog);
                _.defer(function () { $.modal.resize(); });
            }
        });
    },

    bind: function (dialog) {
        var self = this;
        var $dialog = $(dialog.data[0]);
        $dialog.on('click', '.NB-ask-submit', function () {
            var question = ($dialog.find('.NB-ask-question').val() || '').trim();
            var hours = parseInt($dialog.find('.NB-ask-hours').val(), 10) || 72;
            var scope = self.scope_from_value($dialog.find('.NB-ask-scope').val());
            if (question.length < 3) {
                $dialog.find('.NB-ask-result').text(gettext('Ask a question first.'));
                return;
            }
            $dialog.find('.NB-ask-submit').prop('disabled', true);
            $dialog.find('.NB-ask-result').text(gettext('Searching your subscriptions…'));
            $.ajax({
                url: NEWSBLUR.URLs['ai-ask'],
                type: 'POST',
                contentType: 'application/json',
                dataType: 'json',
                data: JSON.stringify({question: question, hours: hours, scope: scope}),
                success: function (data) {
                    $dialog.find('.NB-ask-submit').prop('disabled', false);
                    if (data && data.code === 1) {
                        if (data.answer) {
                            self.render_answer($dialog, data.answer, data.sources || []);
                        } else if (data.digest_id) {
                            $dialog.find('.NB-ask-result').text(gettext('Working…'));
                            self.poll($dialog, data.digest_id);
                        }
                    } else {
                        $dialog.find('.NB-ask-result').text((data && data.message) || gettext('Could not answer that question.'));
                    }
                },
                error: function () {
                    $dialog.find('.NB-ask-submit').prop('disabled', false);
                    $dialog.find('.NB-ask-result').text(gettext('Could not answer that question.'));
                }
            });
        });
    },

    poll: function ($dialog, digestId) {
        var self = this;
        var tries = 0;
        var tick = function () {
            tries += 1;
            $.get(NEWSBLUR.URLs['ai-digest-detail'].replace('{digest_id}', digestId), function (data) {
                if (data && data.status === 'done') {
                    var sources = data.sources || ((data.sections || [])[0] || {}).stories || [];
                    self.render_answer($dialog, data.overview || '', sources);
                } else if (data && data.status === 'error') {
                    $dialog.find('.NB-ask-result').text(data.error || gettext('Could not answer that question.'));
                } else if (tries < 30) {
                    setTimeout(tick, 2000);
                } else {
                    $dialog.find('.NB-ask-result').text(gettext('The answer is taking too long. Try again later.'));
                }
            });
        };
        tick();
    },

    render_answer: function ($dialog, answer, sources) {
        var $result = $dialog.find('.NB-ask-result').empty();
        $('<div class="NB-ask-answer"></div>').text(answer).appendTo($result);
        if (sources.length) {
            var $list = $('<ul class="NB-ask-sources"></ul>').appendTo($result);
            _.each(sources, function (source) {
                var $item = $('<li></li>').appendTo($list);
                if (/^https?:\/\//i.test(source.permalink || '')) {
                    $('<a target="_blank" rel="noopener noreferrer"></a>')
                        .attr('href', source.permalink).text(source.title || source.hash).appendTo($item);
                } else {
                    $item.text(source.title || source.hash);
                }
            });
        }
        $(window).trigger('resize.simplemodal');
    }
};

// The Ask button lives in the saved-search header, which is also visible when a
// reader has no saved searches. Bind once at the document level so the Q&A entry
// point does not depend on the SavedSearches view's delegated events.
$(document).on('click.NBAsk', '.NB-ai-ask', function (e) {
    e.preventDefault();
    e.stopPropagation();
    NEWSBLUR.Views.AskDialog.open();
});
