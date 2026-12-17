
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
        $('.NB-tracking-menu').attr('hidden', 'hidden');
        $('.NB-tracking-toggle').attr('aria-expanded', 'false');
        NEWSBLUR.Views.EventBrowser.open();
    },

    open_topic_editor: function (e) {
        e.preventDefault();
        e.stopPropagation();
        $('.NB-tracking-menu').attr('hidden', 'hidden');
        $('.NB-tracking-toggle').attr('aria-expanded', 'false');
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
            '<div class="NB-topic-new-bar" role="status" aria-live="polite" hidden></div>' +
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
            var topic = data.topic || {};
            var newCount = data.new_count || 0;
            var $newBar = $('.NB-topic-new-bar').empty().removeAttr('hidden');
            var refreshTopic = function () {
                $.modal.close();
                _.delay(function () { self.open_results(id); }, 100);
            };
            var paintNewBar = function () {
                $newBar.empty();
                if (newCount > 0) {
                    $newBar.append($('<span></span>').text(
                        interpolate(gettext('%(count)s new since you last looked · %(sources)s sources · %(events)s events'), {
                            count: data.new_count_truncated ? '200+' : newCount,
                            sources: data.new_source_count || 0,
                            events: data.new_event_count || 0
                        }, true)
                    ));
                    if (data.new_count_truncated) {
                        $newBar.append($('<span class="NB-topic-new-truncated"></span>').text(gettext('Showing the newest 200 new matches; marking confirms all new matches up to this snapshot.')));
                    }
                    var markLabel = data.new_count_truncated
                        ? gettext('Mark all 200+ as seen')
                        : interpolate(gettext('Mark %(count)s as seen'), { count: newCount }, true);
                    $('<button type="button" class="NB-topic-mark-seen"></button>')
                        .text(markLabel)
                        .on('click', function () {
                            var $button = $(this).prop('disabled', true);
                            var snapshot = data.snapshot || {};
                            if (!snapshot.token || !snapshot.query_version) {
                                $button.prop('disabled', false);
                                $newBar.append($('<span class="NB-topic-error"></span>').text(gettext('Refresh this topic before marking it seen.')));
                                return;
                            }
                            var upTo = snapshot.cap_story_id != null ? snapshot.cap_story_id : data.max_story_id;
                            $.post(NEWSBLUR.URLs['saved-search-mark-seen'], {
                                id: topic.id,
                                up_to_id: upTo,
                                snapshot_token: snapshot.token,
                                query_version: snapshot.query_version
                            }, function (result) {
                                if (result && result.code === 0) {
                                    var search = result.search || {};
                                    data.new_count = search.new_count || 0;
                                    data.new_source_count = search.new_source_count || 0;
                                    data.new_event_count = search.new_event_count || 0;
                                    data.new_count_truncated = !!search.new_count_truncated;
                                    data.snapshot = result.snapshot || data.snapshot;
                                    newCount = data.new_count;
                                    $body.find('.NB-topic-results-meta').text(
                                        interpolate(gettext('%(count)s matching stories · %(new)s new · updated %(updated)s'), {
                                            count: data.stories.length,
                                            new: newCount,
                                            updated: (topic.updated || '').slice(0, 16).replace('T', ' ')
                                        }, true)
                                    );
                                    $body.find('.NB-topic-result-new').removeClass('NB-topic-result-new');
                                    $body.find('.NB-topic-new-badge').remove();
                                    if (newCount > 0) {
                                        paintNewBar();
                                    } else {
                                        $newBar.empty().text(gettext('No new stories since you last looked.'));
                                    }
                                    $newBar.append($('<span class="NB-topic-marked"></span>').text(gettext('Topic marked as seen.')));
                                    _.defer(function () { $.modal.resize(); });
                                } else {
                                    $button.prop('disabled', false);
                                    $newBar.find('.NB-topic-error, .NB-topic-refresh').remove();
                                    $newBar.append($('<span class="NB-topic-error"></span>').text((result && result.message) || gettext('Could not mark this topic as seen.')));
                                    $('<button type="button" class="NB-topic-refresh"></button>')
                                        .text(gettext('Refresh topic'))
                                        .on('click', refreshTopic)
                                        .appendTo($newBar);
                                }
                            }).fail(function () {
                                $button.prop('disabled', false);
                                $newBar.find('.NB-topic-error, .NB-topic-refresh').remove();
                                $newBar.append($('<span class="NB-topic-error"></span>').text(gettext('Could not mark this topic as seen.')));
                                $('<button type="button" class="NB-topic-refresh"></button>')
                                    .text(gettext('Refresh topic'))
                                    .on('click', refreshTopic)
                                    .appendTo($newBar);
                            });
                        })
                        .appendTo($newBar);
                } else {
                    $newBar.text(gettext('No new stories since you last looked.'));
                }
                _.defer(function () { $.modal.resize(); });
            };
            paintNewBar();
            var $meta = $('<div class="NB-topic-results-meta"></div>').text(
                interpolate(gettext('%(count)s matching stories · %(new)s new · updated %(updated)s'), {
                    count: data.stories.length,
                    new: newCount,
                    updated: (topic.updated || '').slice(0, 16).replace('T', ' ')
                }, true)
            );
            $body.append($meta);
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
                        data: JSON.stringify({kind: 'topic', topic_id: topic.id})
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
                        NEWSBLUR.Views.AskDialog.open({kind: 'topic', topic_id: topic.id});
                    })
            );
            $body.append(
                $('<a class="NB-topic-brief NB-button"></a>')
                    .attr('href', NEWSBLUR.URLs['briefs-workspace'] + '?new=1&topic_id=' + encodeURIComponent(topic.id))
                    .text(gettext('Configure incremental brief'))
            );
            var $share = $('<button type="button" class="NB-topic-share"></button>')
                .text(gettext(topic.shared ? 'Copy shared link' : 'Share topic'))
                .attr('data-id', topic.id);
            $body.append($share);
            if (topic.shared) {
                $body.append($('<button type="button" class="NB-topic-revoke"></button>')
                    .text(gettext('Stop sharing'))
                    .attr('data-id', topic.id));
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
            if (!data.stories.length) {
                $body.append($('<div class="NB-topic-empty"></div>').text(gettext('No matching stories yet.')));
                return;
            }
            var $researchBar = $('<div class="NB-topic-research-bar"></div>');
            var $selectAll = $('<button type="button" class="NB-topic-select-all"></button>').text(gettext('Select all visible'));
            var $research = $('<button type="button" class="NB-topic-research" disabled></button>').text(gettext('Research selected'));
            var $archive = $('<button type="button" class="NB-topic-archive" disabled></button>').text(gettext('Archive selected'));
            var $selectionNote = $('<span class="NB-topic-selection-note" role="status"></span>');
            var selectedHashes = function () {
                var hashes = [];
                $body.find('.NB-topic-research-check:checked').each(function () {
                    hashes.push($(this).val());
                });
                return hashes;
            };
            var updateResearch = function () {
                var count = selectedHashes().length;
                $research.prop('disabled', !count).text(count
                    ? interpolate(gettext('Research %(count)s selected'), {count: count}, true)
                    : gettext('Research selected'));
                $archive.prop('disabled', !count).text(count
                    ? interpolate(gettext('Archive %(count)s selected'), {count: count}, true)
                    : gettext('Archive selected'));
            };
            $selectAll.on('click', function () {
                var $checks = $body.find('.NB-topic-research-check');
                var all = $checks.length && $checks.filter(':checked').length === $checks.length;
                $checks.prop('checked', false);
                if (!all) {
                    $checks.slice(0, 20).prop('checked', true);
                    if ($checks.length > 20) {
                        $selectionNote.text(gettext('Selected the first 20 visible documents. Uncheck any to change the set.'));
                    } else {
                        $selectionNote.text('');
                    }
                }
                updateResearch();
            });
            $research.on('click', function () {
                var hashes = selectedHashes();
                if (!hashes.length) return;
                var base = $('#NB-search-app').data('search-page-url') || '/search/';
                var encoded = encodeURIComponent(hashes.join(','));
                window.location.href = base + '?hashes=' + encoded + '&selected=' + encoded;
            });
            $archive.on('click', function () {
                var hashes = selectedHashes();
                if (!hashes.length) return;
                var base = NEWSBLUR.URLs['knowledge-page'] || '/saved/knowledge';
                window.location.href = base + '?archive=1&hashes=' + encodeURIComponent(hashes.join(','));
            });
            $researchBar.append($selectAll).append($research).append($archive).append($selectionNote);
            $body.append($researchBar);
            $body.on('change.topic-research', '.NB-topic-research-check', function () {
                var $checks = $body.find('.NB-topic-research-check:checked');
                if ($checks.length > 20) {
                    $(this).prop('checked', false);
                    $selectionNote.text(gettext('Select at most 20 documents. Uncheck another first.'));
                } else {
                    $selectionNote.text('');
                }
                updateResearch();
            });
            var $list = $('<ul class="NB-topic-results-list"></ul>');
            _.each(data.stories, function (story) {
                var $item = $('<li></li>');
                if (story.is_new) $item.addClass('NB-topic-result-new');
                var $check = $('<input type="checkbox" class="NB-topic-research-check">')
                    .attr('value', story.story_hash)
                    .attr('aria-label', interpolate(gettext('Select %(title)s'), {title: story.story_title || gettext('Untitled')}, true));
                $item.append($('<label class="NB-topic-result-check"></label>').append($check));
                var $link = $('<a target="_blank" rel="noopener noreferrer"></a>')
                    .attr('href', story.story_permalink || '#')
                    .text(story.story_title || gettext('Untitled'));
                if (!story.story_permalink) $link.removeAttr('href');
                $item.append($link);
                if (story.is_new) {
                    $item.append($('<span class="NB-topic-new-badge"></span>').text(gettext('New')));
                }
                if (story.event) {
                    $item.append($('<span class="NB-topic-event"></span>').text(
                        interpolate(gettext('%(count)s reports · %(sources)s sources'), {
                            count: story.event.story_count, sources: story.event.source_count
                        }, true)
                    ));
                    $item.append($('<button type="button" class="NB-topic-event-open"></button>')
                        .text(gettext('Event timeline'))
                        .on('click', function () {
                            var storyHash = story.story_hash;
                            $.modal.close();
                            _.delay(function () {
                                NEWSBLUR.Views.EventBrowser.open_event(storyHash);
                            }, 120);
                        }));
                }
                $list.append($item);
            });
            $body.append($list);
            _.defer(function () { $.modal.resize(); });
        }).fail(function () {
            $('.NB-topic-results-body').text(gettext('Could not load this topic.'));
            _.defer(function () { $.modal.resize(); });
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

    open_event: function (storyHash) {
        if (!storyHash || $('.NB-event-browser').length) return;
        var html = '' +
            '<div class="NB-event-browser">' +
            '  <h2 class="NB-topic-title">' + _.escape(gettext('Event timeline')) + '</h2>' +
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
                $(dialog.data[0]).on('click', '.NB-event-close', function () { $.modal.close(); });
                _.defer(function () { $.modal.resize(); });
                NEWSBLUR.Views.EventBrowser.open_cluster('', storyHash);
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

    scope_options: function (topics, events) {
        var options = [{value: 'all', label: gettext('All subscriptions')}];
        var seen = {all: true};
        var feed = NEWSBLUR.reader && NEWSBLUR.reader.active_feed;
        if (feed && /^\d+$/.test(String(feed))) {
            options.push({value: 'feed:' + feed, label: gettext('Current feed')});
            seen['feed:' + feed] = true;
        }
        var folders = NEWSBLUR.assets && NEWSBLUR.assets.folders;
        if (folders && folders.each) {
            folders.each(function (model) {
                var title = model && model.get && model.get('folder_title');
                if (!title || title === 'All Site Stories') return;
                var value = 'folder:' + title;
                if (seen[value]) return;
                options.push({value: value, label: interpolate(gettext('Folder: %(name)s'), {name: title}, true)});
                seen[value] = true;
            });
        }
        _.each(topics || [], function (topic) {
            if (topic.kind !== 'topic') return;
            var value = 'topic:' + topic.id;
            if (seen[value]) return;
            options.push({value: value, label: interpolate(gettext('Topic: %(name)s'), {name: topic.name || topic.query}, true)});
            seen[value] = true;
        });
        _.each(events || [], function (event) {
            var story = (event && event.representative) || {};
            var value = 'event:' + (story.story_hash || '');
            if (!story.story_hash || seen[value]) return;
            options.push({value: value, label: interpolate(gettext('Event: %(title)s'), {title: story.story_title || gettext('Untitled')}, true)});
            seen[value] = true;
        });
        return options;
    },

    render_scopes: function ($scope, options, selected) {
        var html = '';
        _.each(options, function (option) {
            html += '<option value="' + _.escape(option.value) + '"' +
                (option.value === selected ? ' selected' : '') + '>' +
                _.escape(option.label) + '</option>';
        });
        $scope.html(html);
    },

    hydrate_scopes: function (dialog, initial_scope) {
        var self = this;
        var $dialog = $(dialog.data[0]);
        var $scope = $dialog.find('.NB-ask-scope');
        var selected = $scope.val() || 'all';
        if (initial_scope && initial_scope.kind === 'topic') selected = 'topic:' + initial_scope.topic_id;
        if (initial_scope && initial_scope.kind === 'event') selected = 'event:' + initial_scope.story_hash;
        var topics = $.get(NEWSBLUR.URLs['load-saved-searches']);
        var events = $.get(NEWSBLUR.URLs['event-clusters'], {hours: 72, limit: 8});
        $.when(topics, events).done(function (topicResponse, eventResponse) {
            var topicData = topicResponse && topicResponse[0] ? topicResponse[0] : topicResponse;
            var eventData = eventResponse && eventResponse[0] ? eventResponse[0] : eventResponse;
            var options = self.scope_options(
                (topicData && topicData.searches) || [],
                (eventData && eventData.clusters) || []
            );
            if (selected && !_.findWhere(options, {value: selected})) {
                options.push({value: selected, label: gettext('Current selection')});
            }
            self.render_scopes($scope, options, selected);
            $dialog.find('.NB-ask-submit').prop('disabled', false);
            $dialog.find('.NB-ask-scope-status').text('');
            _.defer(function () { $.modal.resize(); });
        }).fail(function () {
            $dialog.find('.NB-ask-submit').prop('disabled', false);
            $dialog.find('.NB-ask-scope-status').text(
                gettext('Could not load topics and events. All subscriptions and the current feed still work.')
            );
            $dialog.find('.NB-ask-retry').prop('hidden', false);
        });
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
        var options = this.scope_options([], []);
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
        scope_html += '<option disabled>' + _.escape(gettext('Loading topics and events…')) + '</option>';
        var html = '' +
            '<div class="NB-ask-dialog">' +
            '  <h2 class="NB-ask-title">' + _.escape(gettext('Ask your subscriptions')) + '</h2>' +
            '  <p class="NB-ask-hint">' + _.escape(gettext('Answers use only the stories in the selected time range and include source links. The model never sees your whole library.')) + '</p>' +
            '  <textarea class="NB-ask-question" maxlength="500" rows="4" placeholder="' + _.escape(gettext('What changed this week?')) + '"></textarea>' +
            '  <div class="NB-ask-row"><label>' + _.escape(gettext('Scope')) +
            '    <select class="NB-ask-scope">' + scope_html + '</select>' +
            '    <span class="NB-ask-scope-status" role="status">' + _.escape(gettext('Loading topics and events…')) + '</span>' +
            '    <button type="button" class="NB-ask-retry" hidden>' + _.escape(gettext('Retry')) + '</button></label>' +
            '    <label>' + _.escape(gettext('Time range')) +
            '    <select class="NB-ask-hours"><option value="24">24h</option><option value="72" selected>72h</option><option value="168">7d</option></select></label>' +
            '    <button type="button" class="NB-modal-submit-button NB-modal-submit-green NB-ask-submit" disabled>' + _.escape(gettext('Ask')) + '</button>' +
            '  </div>' +
            '  <div class="NB-ask-result"></div>' +
            '</div>';
        var askWidth = window.innerWidth > 680 ? 640 : Math.max(280, window.innerWidth - 20);
        $.modal(html, {
            minWidth: askWidth, maxWidth: askWidth, overlayClose: true,
            onOpen: function (dialog) {
                dialog.container.addClass('NB-modal');
                $(dialog.overlay[0]).show();
                $(dialog.container[0]).show();
                $(dialog.data[0]).show();
                NEWSBLUR.Views.AskDialog.bind(dialog);
                NEWSBLUR.Views.AskDialog.hydrate_scopes(dialog, initial_scope);
                _.defer(function () { $.modal.resize(); });
            }
        });
    },

    load_events: function (dialog) {
        var $dialog = $(dialog.data[0]);
        var $scope = $dialog.find('.NB-ask-scope');
        $.get(NEWSBLUR.URLs['event-clusters'], {hours: 72, limit: 8}, function (data) {
            _.each((data && data.clusters) || [], function (cluster) {
                var story = cluster.representative || {};
                var value = 'event:' + (story.story_hash || '');
                if (!story.story_hash || $scope.find('option[value="' + value + '"]').length) return;
                $scope.append($('<option></option>').attr('value', value).text(
                    interpolate(gettext('Event: %(title)s'), {title: story.story_title || gettext('Untitled')}, true)
                ));
            });
            _.defer(function () { $.modal.resize(); });
        });
    },

    bind: function (dialog) {
        var self = this;
        var $dialog = $(dialog.data[0]);
        $dialog.on('click', '.NB-ask-retry', function () {
            $dialog.find('.NB-ask-retry').prop('hidden', true);
            $dialog.find('.NB-ask-scope-status').text(gettext('Loading topics and events…'));
            $dialog.find('.NB-ask-submit').prop('disabled', true);
            self.hydrate_scopes(dialog);
        });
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
                            self.render_answer($dialog, data.answer, data.sources || [], data.retrieval, data);
                        } else if (data.digest_id) {
                            $dialog.find('.NB-ask-result').text(gettext('Working…'));
                            self.poll($dialog, data.digest_id);
                        }
                    } else if (data && data.retrieval === 'no_match') {
                        self.render_answer($dialog, '', [], 'no_match', data);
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
            $.get(NEWSBLUR.URLs['ai-digest-detail'].replace('{digest_id}', digestId), function (payload) {
                var data = (payload && payload.digest) || payload || {};
                if (data && data.status === 'done') {
                    var sources = data.sources || ((data.sections || [])[0] || {}).stories || [];
                    self.render_answer($dialog, data.overview || '', sources, data.retrieval || (data.options || {}).retrieval, data);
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

    render_answer: function ($dialog, answer, sources, retrieval, meta) {
        var $result = $dialog.find('.NB-ask-result').empty();
        var labels = {
            exact: gettext('Matched your question'),
            relaxed: gettext('Few exact matches; showing related stories'),
            no_match: gettext('No relevant stories in this scope and time range')
        };
        var details = [];
        if (meta && meta.window_hours) details.push(interpolate(gettext('Last %(hours)s h'), {hours: meta.window_hours}, true));
        if (meta && typeof meta.story_count === 'number') details.push(interpolate(gettext('%(count)s stories'), {count: meta.story_count}, true));
        if (sources.length) details.push(interpolate(gettext('%(count)s sources'), {count: sources.length}, true));
        $('<div class="NB-ask-retrieval"></div>')
            .text((labels[retrieval] || '') + (details.length ? ' · ' + details.join(' · ') : ''))
            .appendTo($result);
        if (answer) $('<div class="NB-ask-answer"></div>').text(answer).appendTo($result);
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

// ==========================================
// = Scheduled briefs and in-app notifications =
// ==========================================

NEWSBLUR.Views.ScheduledDigestDialog = {
    DATA: null,
    FEEDS: null,

    open: function (schedule) {
        var self = this;
        if ($('.NB-brief-dialog').length) return;
        var html = [
            '<div class="NB-brief-dialog">',
            '<div class="NB-brief-list-view">',
            '<div class="NB-brief-head"><div><h3 class="NB-brief-title">' + gettext('Scheduled AI briefs') + '</h3>',
            '<p class="NB-brief-hint">' + gettext('Briefs run only when you enable them. Each run uses your AI budget and is delivered here as an in-app notification.') + '</p></div>',
            '<button type="button" class="NB-modal-submit-button NB-brief-new">' + gettext('New brief') + '</button></div>',
            '<div class="NB-brief-list"></div>',
            '</div>',
            '<form class="NB-brief-form" hidden>',
            '<div class="NB-brief-head"><div><h3 class="NB-brief-form-title">' + gettext('Create a brief') + '</h3>',
            '<p class="NB-brief-hint NB-brief-form-hint">' + gettext('Choose when it runs and which stories it may use. New briefs start paused.') + '</p></div>',
            '<button type="button" class="NB-brief-back">' + gettext('Back to briefs') + '</button></div>',
            '<input type="hidden" name="id">',
            '<div class="NB-brief-grid">',
            '<label>' + gettext('Name') + '<input name="name" maxlength="128" required></label>',
            '<label>' + gettext('Cadence') + '<select name="cadence"><option value="daily">' + gettext('Daily') + '</option><option value="weekly">' + gettext('Weekly') + '</option></select></label>',
            '<label>' + gettext('Local time') + '<input type="time" name="local_time" value="09:00" required></label>',
            '<label class="NB-brief-weekday">' + gettext('Weekday') + '<select name="weekday"><option value="0">' + gettext('Monday') + '</option><option value="1">' + gettext('Tuesday') + '</option><option value="2">' + gettext('Wednesday') + '</option><option value="3">' + gettext('Thursday') + '</option><option value="4">' + gettext('Friday') + '</option><option value="5">' + gettext('Saturday') + '</option><option value="6">' + gettext('Sunday') + '</option></select></label>',
            '<label>' + gettext('Timezone') + '<select name="timezone"><option>Asia/Shanghai</option><option>Asia/Tokyo</option><option>Asia/Seoul</option><option>Asia/Taipei</option><option>Asia/Hong_Kong</option><option>Asia/Singapore</option><option>UTC</option><option>Europe/London</option><option>Europe/Berlin</option><option>Europe/Paris</option><option>America/New_York</option><option>America/Chicago</option><option>America/Los_Angeles</option><option>America/Toronto</option><option>Australia/Sydney</option></select></label>',
            '<label>' + gettext('Window (hours)') + '<input type="number" name="window_hours" min="1" max="168" value="24"></label>',
            '</div>',
            '<label>' + gettext('Source') + '<select name="scope_kind"><option value="all">' + gettext('All subscriptions') + '</option><option value="feeds">' + gettext('Selected feeds') + '</option><option value="folder">' + gettext('A folder') + '</option><option value="topic">' + gettext('A topic') + '</option></select></label>',
            '<div class="NB-brief-feeds NB-brief-source-field"><div class="NB-brief-field-label">' + gettext('Choose feeds') + '</div><div class="NB-brief-feed-list"></div></div>',
            '<label class="NB-brief-folder NB-brief-source-field">' + gettext('Folder') + '<select name="folder"></select></label>',
            '<label class="NB-brief-topic NB-brief-source-field">' + gettext('Topic') + '<select name="topic_id"></select></label>',
            '<details class="NB-brief-advanced"><summary>' + gettext('Advanced options') + '</summary>',
            '<div class="NB-brief-grid">',
            '<label>' + gettext('Max stories') + '<input type="number" name="max_stories" min="1" max="100" value="40"></label>',
            '<label>' + gettext('Style') + '<select name="style"><option value="brief">' + pgettext('summary length', 'Brief') + '</option><option value="detailed">' + pgettext('summary length', 'Detailed') + '</option></select></label>',
            '<label>' + gettext('Language') + '<select name="language"><option value="auto">' + gettext('Follow interface') + '</option><option value="zh-Hans">' + gettext('Chinese') + '</option><option value="zh-Hant">' + gettext('Traditional Chinese') + '</option><option value="en">English</option><option value="ja">' + gettext('Japanese') + '</option><option value="ko">' + gettext('Korean') + '</option><option value="fr">' + gettext('French') + '</option><option value="de">' + gettext('German') + '</option><option value="es">' + gettext('Spanish') + '</option></select></label>',
            '<label class="NB-brief-source-languages">' + gettext('Source languages') + '<select multiple name="source_languages" size="6"><option value="zh">' + gettext('Chinese') + '</option><option value="en">English</option><option value="ja">' + gettext('Japanese') + '</option><option value="ko">' + gettext('Korean') + '</option><option value="fr">' + gettext('French') + '</option><option value="de">' + gettext('German') + '</option><option value="es">' + gettext('Spanish') + '</option></select></label>',
            '</div>',
            '<label class="NB-brief-check"><input type="checkbox" name="incremental" checked> ' + gettext('Only new or changed stories') + '</label>',
            '</details>',
            '<div class="NB-brief-actions"><button type="submit" class="NB-modal-submit-button NB-brief-submit">' + gettext('Save paused brief') + '</button><button type="button" class="NB-brief-preview">' + gettext('Preview (no AI call)') + '</button><button type="button" class="NB-brief-delete NB-brief-delete-form" hidden>' + gettext('Delete this brief') + '</button><span class="NB-brief-message" role="status"></span></div>',
            '</form>',
            '</div>'
        ].join('');
        var dialogWidth = window.innerWidth > 760 ? 720 : Math.max(280, window.innerWidth - 20);
        $.modal(html, {
            maxWidth: dialogWidth,
            minWidth: dialogWidth,
            overlayClose: true,
            onOpen: function (dialog) {
                dialog.container.addClass('NB-modal');
                $(dialog.overlay[0]).show();
                $(dialog.container[0]).show();
                $(dialog.data[0]).show();
                self.bind(dialog);
                if (schedule && schedule.topic_id) $(dialog.data[0]).data('prefill-topic', schedule.topic_id);
                self.load(dialog, function () {
                    if (schedule === 'new' || (schedule && schedule.new)) self.new(dialog, schedule.topic_id);
                    else if (schedule) self.edit(dialog, schedule.id || schedule);
                });
                _.defer(function () { $.modal.resize(); });
            }
        });
    },

    bind: function (dialog) {
        var self = this;
        var $dialog = $(dialog.data[0]);
        $dialog.on('change', 'select[name=scope_kind]', function () { self.scope_fields($dialog); });
        $dialog.on('change', 'select[name=cadence]', function () { self.scope_fields($dialog); });
        $dialog.on('submit', 'form.NB-brief-form', function (e) { e.preventDefault(); self.save(dialog); });
        $dialog.on('click', 'details > summary', function () {
            _.defer(function () { $.modal.resize(); });
        });
        $dialog.on('click', '.NB-brief-new', function () { self.new(dialog); });
        $dialog.on('click', '.NB-brief-back', function () { self.show_list(dialog); });
        $dialog.on('click', '.NB-brief-preview', function () { self.preview(dialog); });
        $dialog.on('click', '.NB-brief-edit', function () { self.edit(dialog, $(this).attr('data-id')); });
        $dialog.on('click', '.NB-brief-toggle', function () {
            var id = $(this).attr('data-id');
            var action = $(this).attr('data-action');
            $.ajax({
                url: NEWSBLUR.URLs['scheduled-digest-toggle'], type: 'POST',
                contentType: 'application/json', dataType: 'json',
                headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
                data: JSON.stringify({id: parseInt(id, 10), action: action})
            }).done(function () { self.load(dialog); });
        });
        $dialog.on('click', '.NB-brief-run', function () {
            var id = $(this).attr('data-id');
            if (!window.confirm(gettext('Run this brief now? It will use your AI budget.'))) return;
            $(this).prop('disabled', true);
            $.ajax({
                url: NEWSBLUR.URLs['scheduled-digest-run'], type: 'POST',
                contentType: 'application/json', dataType: 'json',
                headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
                data: JSON.stringify({id: parseInt(id, 10)})
            }).done(function (data) {
                $dialog.find('.NB-brief-message').text((data && (data.message || data.status)) || '');
                self.load(dialog);
            }).always(function () { $dialog.find('.NB-brief-run[data-id="' + id + '"]').prop('disabled', false); });
        });
        $dialog.on('click', '.NB-brief-delete', function () {
            var id = $(this).attr('data-id');
            if (!window.confirm(gettext('Delete this brief? Existing notifications stay in your history.'))) return;
            $.ajax({
                url: NEWSBLUR.URLs['scheduled-digest-toggle'], type: 'POST',
                contentType: 'application/json', dataType: 'json',
                headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
                data: JSON.stringify({id: parseInt(id, 10), action: 'delete'})
            }).done(function () { self.load(dialog); });
        });
    },

    show_list: function (dialog) {
        var $dialog = $(dialog.data[0]);
        $dialog.find('.NB-brief-form').attr('hidden', 'hidden');
        $dialog.find('.NB-brief-list-view').removeAttr('hidden');
        $dialog.find('.NB-brief-message').text('');
        _.defer(function () { $.modal.resize(); });
    },

    show_form: function (dialog) {
        var $dialog = $(dialog.data[0]);
        $dialog.find('.NB-brief-list-view').attr('hidden', 'hidden');
        $dialog.find('.NB-brief-form').removeAttr('hidden');
        _.defer(function () { $.modal.resize(); });
    },

    scope_fields: function ($dialog) {
        var kind = $dialog.find('select[name=scope_kind]').val();
        var weekly = $dialog.find('select[name=cadence]').val() === 'weekly';
        $dialog.find('.NB-brief-weekday').toggle(weekly);
        $dialog.find('.NB-brief-feeds').toggle(kind === 'feeds');
        $dialog.find('.NB-brief-folder').toggle(kind === 'folder');
        $dialog.find('.NB-brief-topic').toggle(kind === 'topic');
    },

    new: function (dialog, topicId) {
        var $dialog = $(dialog.data[0]);
        $dialog.find('form.NB-brief-form')[0].reset();
        $dialog.find('input[name=id]').val('');
        $dialog.find('select[name=scope_kind]').val('all');
        $dialog.find('select[name=cadence]').val('daily');
        $dialog.find('.NB-brief-form-title').text(gettext('Create a brief'));
        $dialog.find('.NB-brief-form-hint').text(gettext('Choose when it runs and which stories it may use. New briefs start paused.'));
        $dialog.find('.NB-brief-submit').text(gettext('Save paused brief'));
        $dialog.find('.NB-brief-delete-form').attr('hidden', 'hidden').removeAttr('data-id');
        $dialog.find('.NB-brief-message').text('');
        if (topicId) {
            $dialog.data('prefill-topic', topicId);
            $dialog.find('select[name=scope_kind]').val('topic');
        }
        this.scope_fields($dialog);
        this.apply_topic_prefill($dialog);
        this.show_form(dialog);
        $dialog.find('input[name=name]').trigger('focus');
    },

    apply_topic_prefill: function ($dialog) {
        var topicId = $dialog.data('prefill-topic');
        if (!topicId) return;
        var $topic = $dialog.find('select[name=topic_id]');
        var $option = $topic.find('option').filter(function () { return this.value === String(topicId); }).first();
        if (!$option.length) return;
        $topic.val(String(topicId));
        $dialog.find('select[name=scope_kind]').val('topic');
        if (!$dialog.find('input[name=name]').val()) {
            $dialog.find('input[name=name]').val(($option.attr('data-name') || $option.text()).slice(0, 128));
        }
        $dialog.find('.NB-brief-form-hint').text(
            interpolate(gettext('This brief will use the topic “%(topic)s”. It starts paused and only runs after you enable it.'), {
                topic: $option.text()
            }, true)
        );
        this.scope_fields($dialog);
    },

    edit: function (dialog, id) {
        var $dialog = $(dialog.data[0]);
        var item = ($dialog.data('schedules') || []).filter(function (row) {
            return row.id === parseInt(id, 10);
        })[0];
        if (!item) return;
        this.fill(dialog, item);
        this.show_form(dialog);
    },

    fill: function (dialog, item) {
        var $dialog = $(dialog.data[0]);
        $dialog.find('.NB-brief-form-title').text(gettext('Edit brief'));
        $dialog.find('.NB-brief-form-hint').text(gettext('Saving keeps the current status; use Pause or Resume in the list to change it.'));
        $dialog.find('.NB-brief-submit').text(item.active ? gettext('Save') : gettext('Save paused brief'));
        $dialog.find('.NB-brief-delete-form').removeAttr('hidden').attr('data-id', item.id);
        $dialog.find('input[name=id]').val(item.id);
        $dialog.find('input[name=name]').val(item.name);
        $dialog.find('select[name=cadence]').val(item.cadence);
        $dialog.find('input[name=local_time]').val(item.local_time);
        $dialog.find('select[name=weekday]').val(String(item.weekday == null ? 0 : item.weekday));
        var $timezone = $dialog.find('select[name=timezone]');
        if (item.timezone && !$timezone.find('option').filter(function () { return this.value === item.timezone; }).length) {
            $timezone.append($('<option>').val(item.timezone).text(item.timezone));
        }
        $timezone.val(item.timezone);
        $dialog.find('select[name=scope_kind]').val(item.scope_kind);
        $dialog.find('input[name=feed_ids]').val((item.feed_ids || []).join(', '));
        $dialog.find('select[name=folder]').val(item.folder || '');
        $dialog.find('select[name=topic_id]').val(item.topic_id || '');
        $dialog.find('input[name=window_hours]').val(item.window_hours);
        $dialog.find('input[name=max_stories]').val(item.max_stories);
        $dialog.find('select[name=style]').val(item.style);
        $dialog.find('select[name=language]').val(item.language);
        $dialog.find('select[name=source_languages]').val(item.source_languages || []);
        $dialog.find('input[name=incremental]').prop('checked', !!item.incremental);
        $dialog.find('.NB-brief-feed-list input[type=checkbox]').each(function () {
            $(this).prop('checked', (item.feed_ids || []).indexOf(parseInt($(this).val(), 10)) !== -1);
        });
        this.scope_fields($dialog);
    },

    status_label: function (status) {
        var labels = {
            active: gettext('Active'), paused: gettext('Paused'),
            done: gettext('Done'), no_new_content: gettext('No new stories'),
            budget_blocked: gettext('Budget blocked'), worker_blocked: gettext('AI worker unavailable'),
            error: gettext('Error'), cancelled: gettext('Cancelled'),
            pending: gettext('Pending'), dispatched: gettext('Queued'), running: gettext('Running')
        };
        return labels[status] || status || '';
    },

    cadence_label: function (item) {
        if (item.cadence === 'weekly') {
            var days = [gettext('Monday'), gettext('Tuesday'), gettext('Wednesday'), gettext('Thursday'), gettext('Friday'), gettext('Saturday'), gettext('Sunday')];
            return interpolate(gettext('Weekly on %(day)s at %(time)s'), {
                day: days[item.weekday == null ? 0 : item.weekday], time: item.local_time
            }, true);
        }
        return interpolate(gettext('Daily at %(time)s'), {time: item.local_time}, true);
    },

    render_history: function (item) {
        var $details = $('<details class="NB-brief-history"></details>');
        $('<summary></summary>').text(gettext('Run history')).appendTo($details);
        if (!item.runs || !item.runs.length) {
            $('<p class="NB-brief-empty"></p>').text(gettext('No runs yet.')).appendTo($details);
            return $details;
        }
        var $list = $('<ul></ul>').appendTo($details);
        _.each(item.runs, function (run) {
            var when = (run.scheduled_for || '').slice(0, 16).replace('T', ' ');
            var line = when + ' · ' + this.status_label(run.status) +
                ' · ' + interpolate(gettext('%(new)s new / %(candidate)s candidates'), {
                    new: run.new_count || 0, candidate: run.candidate_count || 0
                }, true);
            var $item = $('<li></li>').text(line).appendTo($list);
            if (run.digest_id) {
                $('<a></a>').attr('href', NEWSBLUR.URLs['ai-brief-page'].replace('{digest_id}', run.digest_id))
                    .attr('target', '_blank').attr('rel', 'noopener').text(gettext('Open brief')).appendTo($item);
            }
            if (run.error) $('<span class="NB-brief-run-error"></span>').text(run.error).appendTo($item);
        }, this);
        return $details;
    },

    load: function (dialog, callback) {
        var self = this;
        var $dialog = $(dialog.data[0]);
        $.get(NEWSBLUR.URLs['scheduled-digests'], function (data) {
            $dialog.data('schedules', data.schedules || []);
            self.render_list($dialog, data.schedules || []);
            if (callback) callback();
            _.defer(function () { $.modal.resize(); });
        });
        if (!self.FEEDS) {
            $.get(NEWSBLUR.URLs['load-feeds'], {flat: 1, update_counts: false}, function (data) {
                self.FEEDS = data.feeds || {};
                var $feeds = $dialog.find('.NB-brief-feed-list').empty();
                _.each(_.sortBy(_.values(self.FEEDS), 'feed_title'), function (feed) {
                    var id = 'NB-brief-feed-' + feed.id;
                    $('<label class="NB-brief-feed-choice"></label>')
                        .attr('for', id)
                        .append($('<input type="checkbox">').attr('id', id).val(feed.id))
                        .append($('<span></span>').text(feed.feed_title || feed.feed_address || String(feed.id)))
                        .appendTo($feeds);
                });
                var $folder = $dialog.find('select[name=folder]').empty().append('<option value="">' + gettext('Choose a folder') + '</option>');
                _.each(_.keys(data.flat_folders || {}), function (folder) {
                    if (folder && folder.trim()) $('<option></option>').val(folder).text(folder).appendTo($folder);
                });
                self.load_topics($dialog);
            });
        } else {
            self.load_topics($dialog);
        }
    },

    load_topics: function ($dialog) {
        var $topic = $dialog.find('select[name=topic_id]').empty().append('<option value="">' + gettext('Choose a topic') + '</option>');
        $.get(NEWSBLUR.URLs['load-saved-searches'], function (saved) {
            _.each((saved && saved.searches) || [], function (topic) {
                if (topic.kind === 'topic') {
                    $topic.append($('<option></option>').val(topic.id)
                        .attr('data-name', topic.name || '')
                        .text((topic.name || topic.query) + (topic.name && topic.query ? ' · ' + topic.query : '')));
                }
            });
            NEWSBLUR.Views.ScheduledDigestDialog.apply_topic_prefill($dialog);
        });
    },

    render_list: function ($dialog, schedules) {
        var self = this;
        var $list = $dialog.find('.NB-brief-list').empty();
        if (!schedules.length) {
            $list.append($('<p class="NB-brief-empty"></p>').text(gettext('No briefs yet. Create one to get a scheduled summary.')));
            return;
        }
        _.each(schedules, function (item) {
            var $row = $('<div class="NB-brief-row"></div>').attr('data-id', item.id);
            var $main = $('<div class="NB-brief-row-main"></div>').appendTo($row);
            $('<div class="NB-brief-row-title"></div>')
                .append($('<strong></strong>').text(item.name))
                .append($('<span class="NB-brief-status NB-brief-status-' + (item.active ? 'active' : 'paused') + '"></span>').text(
                    item.active ? gettext('Active') : gettext('Paused')
                )).appendTo($main);
            $('<div class="NB-brief-row-meta"></div>').text(
                self.cadence_label(item) + ' · ' + item.timezone +
                (item.next_run_local ? ' · ' + interpolate(gettext('Next: %(when)s'), {when: item.next_run_local}, true) : '') +
                (item.last_status ? ' · ' + self.status_label(item.last_status) : '')
            ).appendTo($main);
            var feed_count = (item.feed_ids || []).length;
            var scope = item.scope_kind === 'feeds' ? (feed_count === 1 ? gettext('1 feed') : interpolate(gettext('%(count)s feeds'), {count: feed_count}, true)) :
                item.scope_kind === 'folder' ? interpolate(gettext('Folder: %(name)s'), {name: item.folder}, true) :
                item.scope_kind === 'topic' ? interpolate(gettext('Topic: %(name)s'), {name: item.topic_name}, true) : gettext('All subscriptions');
            $('<div class="NB-brief-row-scope"></div>').text(scope + ' · ' + interpolate(gettext('Last %(hours)s h'), {hours: item.window_hours}, true)).appendTo($main);
            $main.append(self.render_history(item));
            var $actions = $('<div class="NB-brief-row-actions"></div>').appendTo($row);
            $('<button type="button" class="NB-brief-edit"></button>').attr('data-id', item.id).text(gettext('Edit')).appendTo($actions);
            $('<button type="button" class="NB-brief-toggle"></button>').attr('data-id', item.id).attr('data-action', item.active ? 'pause' : 'resume').text(item.active ? gettext('Pause') : gettext('Resume')).appendTo($actions);
            $('<button type="button" class="NB-brief-run"></button>').attr('data-id', item.id).text(gettext('Run now')).appendTo($actions);
            $list.append($row);
        });
    },

    payload: function ($dialog) {
        var feeds = [];
        $dialog.find('.NB-brief-feed-list input[type=checkbox]:checked').each(function () {
            feeds.push(parseInt($(this).val(), 10));
        });
        return {
            id: $dialog.find('input[name=id]').val() || undefined,
            name: $dialog.find('input[name=name]').val(),
            cadence: $dialog.find('select[name=cadence]').val(),
            local_time: $dialog.find('input[name=local_time]').val(),
            weekday: $dialog.find('select[name=weekday]').val(),
            timezone: $dialog.find('select[name=timezone]').val(),
            scope_kind: $dialog.find('select[name=scope_kind]').val(),
            feed_ids: feeds,
            folder: $dialog.find('select[name=folder]').val(),
            topic_id: $dialog.find('select[name=topic_id]').val(),
            window_hours: $dialog.find('input[name=window_hours]').val(),
            max_stories: $dialog.find('input[name=max_stories]').val(),
            style: $dialog.find('select[name=style]').val(),
            language: $dialog.find('select[name=language]').val(),
            source_languages: $dialog.find('select[name=source_languages]').val() || [],
            incremental: $dialog.find('input[name=incremental]').is(':checked')
        };
    },

    save: function (dialog) {
        var self = this;
        var $dialog = $(dialog.data[0]);
        var editing = !!$dialog.find('input[name=id]').val();
        $.ajax({
            url: NEWSBLUR.URLs['scheduled-digests'], type: 'POST',
            contentType: 'application/json', dataType: 'json',
            headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
            data: JSON.stringify(this.payload($dialog))
        }).done(function (data) {
            if (data && data.code === 1) {
                $dialog.find('.NB-brief-message').text(editing
                    ? gettext('Saved')
                    : gettext('Saved paused. Resume it when you are ready.'));
                self.load(dialog, function () { self.show_list(dialog); });
            } else {
                $dialog.find('.NB-brief-message').text((data && data.message) || gettext('Could not save this brief.'));
            }
        }).fail(function () {
            $dialog.find('.NB-brief-message').text(gettext('Could not save this brief.'));
        });
    },

    preview: function (dialog) {
        var $dialog = $(dialog.data[0]);
        var id = $dialog.find('input[name=id]').val();
        if (!id) {
            $dialog.find('.NB-brief-message').text(gettext('Save the brief first, then preview it.'));
            return;
        }
        $.get(NEWSBLUR.URLs['scheduled-digest-preview'], {id: id}, function (data) {
            $dialog.find('.NB-brief-message').text(data && data.code === 0
                ? interpolate(gettext('%(new)s new of %(candidate)s candidates; no AI call.'), {new: data.new_count, candidate: data.candidate_count}, true)
                : ((data && data.message) || gettext('Could not preview this brief.')));
        });
    }
};

NEWSBLUR.Views.NotificationsDialog = {
    open: function () {
        var self = this;
        if ($('.NB-notifications-dialog').length) return;
        var html = '<div class="NB-notifications-dialog">' +
            '<div class="NB-notifications-head"><h3>' + gettext('Notifications') + '</h3>' +
            '<span class="NB-notifications-count"></span></div>' +
            '<p class="NB-notifications-hint">' + gettext('Unread alerts stay until you read them. Read alerts are kept for a limited time.') + '</p>' +
            '<div class="NB-notifications-list"></div>' +
            '<div class="NB-notifications-foot"><button type="button" class="NB-notifications-more" hidden>' + gettext('Load more') + '</button>' +
            '<button type="button" class="NB-notifications-read-all">' + gettext('Mark all read') + '</button></div></div>';
        var dialogWidth = window.innerWidth > 600 ? 560 : Math.max(280, window.innerWidth - 20);
        $.modal(html, {
            maxWidth: dialogWidth, minWidth: dialogWidth, overlayClose: true,
            onOpen: function (dialog) {
                dialog.container.addClass('NB-modal');
                $(dialog.overlay[0]).show();
                $(dialog.container[0]).show();
                $(dialog.data[0]).show();
                self.bind(dialog);
                self.load(dialog);
                self.recenter(dialog);
            }
        });
    },
    recenter: function (dialog) {
        _.defer(function () {
            $.modal.resize();
            var $container = $(dialog.container);
            var height = $container.outerHeight();
            var viewport = $(window).height();
            if (height && height < viewport - 20) {
                $container.css('top', Math.round((viewport - height) / 2));
            }
        });
    },
    bind: function (dialog) {
        var self = this;
        var $dialog = $(dialog.data[0]);
        $dialog.on('click', '.NB-notification-mark', function () {
            $.ajax({
                url: NEWSBLUR.URLs['reader-notifications'], type: 'POST',
                contentType: 'application/json', dataType: 'json',
                headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
                data: JSON.stringify({id: parseInt($(this).attr('data-id'), 10)})
            }).done(function () { self.load(dialog); });
        });
        $dialog.on('click', '.NB-notifications-read-all', function () {
            $.ajax({
                url: NEWSBLUR.URLs['reader-notifications'], type: 'POST',
                contentType: 'application/json', dataType: 'json',
                headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
                data: JSON.stringify({all: true})
            }).done(function () { self.load(dialog); });
        });
        $dialog.on('click', '.NB-notifications-more', function () {
            var before = $dialog.data('next-before');
            if (before) self.load(dialog, before);
        });
    },
    load: function (dialog, before) {
        var self = this;
        var $dialog = $(dialog.data[0]);
        var params = {limit: 30};
        if (before) params.before = before;
        $.get(NEWSBLUR.URLs['reader-notifications'], params, function (data) {
            var $list = $dialog.find('.NB-notifications-list');
            if (!before) $list.empty();
            $dialog.find('.NB-notifications-count').text(data.unread ? interpolate(gettext('%(count)s unread'), {count: data.unread}, true) : '');
            $('.NB-notifications-badge').text(data.unread || '').toggle(!!data.unread);
            $('.NB-tracking-dot').attr('hidden', !data.unread);
            if (!before && (!data.notifications || !data.notifications.length)) {
                $list.append($('<p class="NB-notification-empty"></p>').text(gettext('Nothing yet.')));
            }
            _.each(data.notifications || [], function (item) {
                var $row = $('<div class="NB-notification-row"></div>');
                $('<div class="NB-notification-title"></div>').text(item.title).appendTo($row);
                $('<div class="NB-notification-body"></div>').text(item.body || '').appendTo($row);
                var $actions = $('<div class="NB-notification-actions"></div>');
                if (/^\/(?!\/)/.test(item.url || '')) {
                    var actionLabel = (item.kind === 'scheduled_error' || item.kind === 'scheduled_blocked')
                        ? gettext('View schedule')
                        : gettext('Open brief');
                    $('<a></a>').attr('href', item.url).text(actionLabel).appendTo($actions);
                }
                if (!item.read) {
                    $('<button type="button" class="NB-notification-mark"></button>')
                        .attr('data-id', item.id).text(gettext('Mark read')).appendTo($actions);
                }
                $actions.appendTo($row);
                $list.append($row);
            });
            $dialog.data('next-before', data.next_before || null);
            $dialog.find('.NB-notifications-more').attr('hidden', !data.has_more);
            self.recenter(dialog);
        });
    }
};

NEWSBLUR.Views.refreshNotificationBadge = function () {
    $.get(NEWSBLUR.URLs['reader-notifications'], function (data) {
        $('.NB-notifications-badge').text(data.unread || '').toggle(!!data.unread);
        $('.NB-tracking-dot').attr('hidden', !data.unread);
    });
};

$(document).on('click.NBTracking', '.NB-tracking-toggle', function (e) {
    e.preventDefault();
    e.stopPropagation();
    var $menu = $(this).siblings('.NB-tracking-menu');
    var open = $menu.attr('hidden');
    $('.NB-tracking-menu').attr('hidden', 'hidden');
    $('.NB-tracking-toggle').attr('aria-expanded', 'false');
    if (open) {
        $menu.removeAttr('hidden');
        $(this).attr('aria-expanded', 'true');
    }
});
$(document).on('click.NBTrackingClose', function (e) {
    if ($(e.target).closest('.NB-tracking').length) return;
    $('.NB-tracking-menu').attr('hidden', 'hidden');
    $('.NB-tracking-toggle').attr('aria-expanded', 'false');
});

$(document).on('click.NBBriefs', '.NB-scheduled-briefs', function (e) {
    e.preventDefault();
    $('.NB-tracking-menu').attr('hidden', 'hidden');
    $('.NB-tracking-toggle').attr('aria-expanded', 'false');
    window.location.href = NEWSBLUR.URLs['briefs-workspace'];
});
$(document).on('click.NBAlerts', '.NB-notifications', function (e) {
    e.preventDefault();
    $('.NB-tracking-menu').attr('hidden', 'hidden');
    $('.NB-tracking-toggle').attr('aria-expanded', 'false');
    NEWSBLUR.Views.NotificationsDialog.open();
});
$(function () {
    if (window.location.hash === '#scheduled-briefs') {
        NEWSBLUR.Views.ScheduledDigestDialog.open();
    }
    if (NEWSBLUR.Views.refreshNotificationBadge) NEWSBLUR.Views.refreshNotificationBadge();
    if (!NEWSBLUR._notificationTimer) {
        NEWSBLUR._notificationTimer = setInterval(function () {
            if (document.visibilityState === 'visible' && NEWSBLUR.Views.refreshNotificationBadge) {
                NEWSBLUR.Views.refreshNotificationBadge();
            }
        }, 60000);
    }
    $(document).on('visibilitychange.NBAlerts', function () {
        if (document.visibilityState === 'visible' && NEWSBLUR.Views.refreshNotificationBadge) {
            NEWSBLUR.Views.refreshNotificationBadge();
        }
    });
});
