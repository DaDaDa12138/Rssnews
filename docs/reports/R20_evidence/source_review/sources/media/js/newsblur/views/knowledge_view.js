/* Saved knowledge workspace: highlights, article notes and tags in one place.
   The server owns every query and every mutation; this file only paints rows
   and sends the small updates the reader already supports. */
(function ($) {
    'use strict';

    var Knowledge = {
        limit: 20,
        offset: 0,
        total: 0,
        query: '',
        tag: '',
        timer: null,
        loading: false,
        items: [],
        open_hashes: {},

        init: function () {
            if (!$('.NB-knowledge').length) return;
            this.$list = $('#NB-knowledge-list');
            this.$count = $('#NB-knowledge-count');
            this.$more = $('#NB-knowledge-more');
            this.$search = $('#NB-knowledge-search');
            this.$tag = $('#NB-knowledge-tag');
            var params = new URLSearchParams(window.location.search);
            this.query = params.get('q') || '';
            this.tag = params.get('tag') || '';
            this.$search.val(this.query);

            this.$search.on('input', _.bind(function () {
                clearTimeout(this.timer);
                this.timer = setTimeout(_.bind(function () {
                    this.query = this.$search.val().trim();
                    this.load(true);
                }, this), 220);
            }, this));
            this.$tag.on('change', _.bind(function () {
                this.tag = this.$tag.val() || '';
                this.load(true);
            }, this));
            this.$search.on('input', _.bind(function () {
                var link = document.querySelector('.NB-knowledge-search-all');
                if (!link) return;
                var q = this.$search.val().trim();
                link.href = '/search/?scope=notes' + (q ? '&q=' + encodeURIComponent(q) : '');
            }, this));
            this.$more.on('click', _.bind(function () { this.load(false); }, this));
            this.$list.on('click', '.NB-knowledge-tag-remove', _.bind(this.remove_tag, this));
            this.$list.on('click', '.NB-knowledge-tag-add', _.bind(this.add_tag, this));
            this.$list.on('click', '.NB-knowledge-note-save', _.bind(this.save_article_note, this));
            this.$list.on('click', '.NB-knowledge-highlight-note-save', _.bind(this.save_highlight_note, this));
            this.$list.on('click', '.NB-knowledge-highlight-delete', _.bind(this.delete_highlight, this));
            this.$list.on('click', '.NB-knowledge-edit-toggle', _.bind(this.toggle_editor, this));
            this.load(true);
        },

        csrf: function () {
            var match = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
            return match ? decodeURIComponent(match[1]) : '';
        },

        url: function (name) {
            return (window.NEWSBLUR && NEWSBLUR.URLs && NEWSBLUR.URLs[name]) || '';
        },

        post: function (url, data) {
            var is_json = typeof data === 'string';
            return $.ajax({
                url: url,
                type: 'POST',
                data: data,
                contentType: is_json ? 'application/json' : 'application/x-www-form-urlencoded; charset=UTF-8',
                processData: !is_json,
                headers: { 'X-CSRFToken': this.csrf() }
            });
        },

        load: function (reset) {
            var self = this;
            if (this.loading) return;
            this.loading = true;
            if (reset) {
                this.offset = 0;
                this.items = [];
                this.$list.empty().append($.make('p', { className: 'NB-app-empty' }, gettext('Loading…')));
            }
            $.getJSON(this.url('knowledge-library'), {
                q: this.query,
                tag: this.tag,
                limit: this.limit,
                offset: this.offset
            }).done(function (data) {
                self.loading = false;
                if (!data || data.code !== 1) {
                    self.$list.empty().append($.make('p', { className: 'NB-app-empty NB-error' },
                        (data && data.message) || gettext('Could not load your saved knowledge.')));
                    return;
                }
                self.total = data.total;
                self.items = reset ? data.items : self.items.concat(data.items);
                self.offset = self.items.length;
                self.paint_tags(data.tags || []);
                self.paint(reset);
            }).fail(function () {
                self.loading = false;
                self.$list.empty().append($.make('p', { className: 'NB-app-empty NB-error' },
                    gettext('Could not load your saved knowledge.')));
            });
        },

        paint_tags: function (tags) {
            var current = this.tag;
            this.$tag.empty().append($.make('option', { value: '' }, gettext('All tags')));
            _.each(tags, _.bind(function (row) {
                this.$tag.append($.make('option', {
                    value: row.tag,
                    selected: row.tag === current
                }, row.tag + ' (' + row.count + ')'));
            }, this));
        },

        paint: function (replace) {
            if (replace) this.$list.empty();
            this.$count.text(interpolate(gettext('%(count)s saved items'), { count: this.total }, true));
            this.$more.prop('hidden', this.offset >= this.total);
            if (!this.items.length) {
                this.$list.append($.make('div', { className: 'NB-app-empty' }, [
                    $.make('p', {}, gettext('No highlights or notes match this view.')),
                    $.make('a', { href: '/saved', className: 'NB-button' }, gettext('Open saved stories'))
                ]));
                return;
            }
            var start = replace ? 0 : this.$list.find('.NB-knowledge-item').length;
            _.each(this.items.slice(start), _.bind(function (item) {
                this.$list.append(this.render_item(item));
            }, this));
        },

        article_url: function (item, highlight_id) {
            var url = '/site/' + item.feed_id + '/?story=' + encodeURIComponent(item.story_hash);
            if (highlight_id) url += '&highlight=' + encodeURIComponent(highlight_id);
            return url;
        },

        truncate: function (text, length) {
            text = (text || '').replace(/\s+/g, ' ').trim();
            return text.length > length ? text.slice(0, length - 1) + '…' : text;
        },

        fill_summary: function ($summary, item) {
            $summary.empty();
            if (item.note) {
                $summary.append($.make('p', { className: 'NB-knowledge-summary-note' }, this.truncate(item.note, 260)));
            }
            if (item.highlights && item.highlights.length) {
                var $quotes = $.make('div', { className: 'NB-knowledge-summary-highlights' });
                _.each(item.highlights.slice(0, 2), function (highlight) {
                    var quote = highlight.quote || '';
                    if (quote) {
                        $quotes.append($.make('blockquote', { className: 'NB-knowledge-summary-quote' }, this.truncate(quote, 220)));
                    }
                    if (highlight.note) {
                        $quotes.append($.make('p', { className: 'NB-knowledge-summary-hnote' }, [
                            gettext('Highlight note: '),
                            this.truncate(highlight.note, 180)
                        ]));
                    }
                }, this);
                if (item.highlights.length > 2) {
                    $quotes.append($.make('span', { className: 'NB-app-meta' },
                        interpolate(gettext('+%(count)s more highlights'), { count: item.highlights.length - 2 }, true)));
                }
                $summary.append($quotes);
            }
            if (item.tags && item.tags.length) {
                var $tags = $.make('div', { className: 'NB-knowledge-summary-tags' });
                _.each(item.tags, function (tag) {
                    $tags.append($.make('span', { className: 'NB-knowledge-tag' }, '#' + tag));
                });
                $summary.append($tags);
            }
            if (!$summary.children().length) {
                $summary.append($.make('p', { className: 'NB-app-meta' }, gettext('No note or highlight yet. Open the editor to add one.')));
            }
        },

        update_summary: function ($item, item) {
            $item.find('.NB-knowledge-summary').replaceWith(this.summary_for(item));
        },

        summary_for: function (item) {
            var $summary = $.make('div', { className: 'NB-knowledge-summary' });
            if (item.note) {
                $summary.append($.make('p', { className: 'NB-knowledge-summary-note' }, item.note));
            } else {
                $summary.append($.make('p', { className: 'NB-knowledge-summary-note NB-app-meta' }, gettext('No story note yet.')));
            }
            if (item.highlights && item.highlights.length) {
                $summary.append($.make('blockquote', { className: 'NB-knowledge-summary-quote' },
                    item.highlights[0].quote || ''));
                if (item.highlights.length > 1) {
                    $summary.append($.make('p', { className: 'NB-app-meta' },
                        interpolate(gettext('%(count)s more highlights'), { count: item.highlights.length - 1 }, true)));
                }
            }
            if (item.tags && item.tags.length) {
                var $tags = $.make('div', { className: 'NB-knowledge-tags NB-knowledge-summary-tags' });
                _.each(item.tags, function (tag) {
                    $tags.append($.make('span', { className: 'NB-knowledge-tag' }, tag));
                });
                $summary.append($tags);
            }
            return $summary;
        },

        editor_for: function (item) {
            var self = this;
            var $editor = $.make('div', { className: 'NB-knowledge-editor' }).prop('hidden', true);
            var $tags = $.make('div', { className: 'NB-knowledge-tags' });
            _.each(item.tags, function (tag) {
                $tags.append($.make('span', { className: 'NB-knowledge-tag' }, [
                    tag,
                    $.make('button', {
                        type: 'button', className: 'NB-knowledge-tag-remove',
                        'data-tag': tag, title: gettext('Remove tag'),
                        'aria-label': interpolate(gettext('Remove tag %(tag)s'), { tag: tag }, true)
                    }, '×')
                ]));
            });
            $tags.append($.make('input', {
                type: 'text', className: 'NB-knowledge-tag-input',
                placeholder: gettext('Add tag'), maxlength: 64
            }));
            $tags.append($.make('button', {
                type: 'button', className: 'NB-knowledge-tag-add'
            }, gettext('Add')));

            var $article_note = $.make('textarea', {
                className: 'NB-knowledge-note',
                rows: 3,
                placeholder: gettext('Write a note about this story…')
            }).val(item.note || '');
            var $article_note_row = $.make('div', { className: 'NB-knowledge-note-row' }, [
                $.make('label', {}, [gettext('Story note'), $article_note]),
                $.make('button', {
                    type: 'button', className: 'NB-button NB-button-quiet NB-knowledge-note-save'
                }, gettext('Save note'))
            ]);

            var $highlights = $.make('div', { className: 'NB-knowledge-highlights' });
            if (!item.highlights.length) {
                $highlights.append($.make('p', { className: 'NB-app-meta' }, gettext('No highlights on this story yet.')));
            }
            _.each(item.highlights, function (highlight) {
                var quote = highlight.quote || '';
                var $block = $.make('div', { className: 'NB-knowledge-highlight' });
                $block.data('highlight', highlight);
                var $quote = $.make('blockquote', {}, quote);
                var $note = $.make('textarea', {
                    className: 'NB-knowledge-highlight-note',
                    rows: 2,
                    placeholder: gettext('Note about this passage…')
                }).val(highlight.note || '');
                var $actions = $.make('div', { className: 'NB-knowledge-highlight-actions' }, [
                    $.make('button', {
                        type: 'button', className: 'NB-button NB-button-quiet NB-knowledge-highlight-note-save'
                    }, gettext('Save note')),
                    $.make('button', {
                        type: 'button', className: 'NB-knowledge-highlight-delete'
                    }, gettext('Delete highlight')),
                    $.make('a', {
                        href: self.article_url(item, highlight.id),
                        className: 'NB-app-link'
                    }, gettext('Open at passage'))
                ]);
                $block.append($quote);
                if (highlight.legacy) {
                    $block.append($.make('p', { className: 'NB-app-meta' }, gettext('Legacy highlight — matched by text.')));
                }
                $block.append($note, $actions);
                $highlights.append($block);
            });
            $editor.append($tags, $article_note_row, $highlights);
            return $editor;
        },

        render_item: function (item) {
            var $item = $.make('article', { className: 'NB-knowledge-item' });
            $item.data('item', item);
            var $title = $.make('a', {
                href: this.article_url(item),
                className: 'NB-knowledge-title'
            }, item.story_title || gettext('Untitled story'));
            var $head = $.make('header', { className: 'NB-knowledge-item-head' }, [
                $.make('h2', {}, [$title]),
                $.make('p', { className: 'NB-app-meta' }, [
                    item.feed_title || gettext('Saved story'),
                    ' · ',
                    (item.starred_date || '').slice(0, 10)
                ])
            ]);

            var $tools = $.make('div', { className: 'NB-knowledge-item-tools' }, [
                $.make('a', {
                    href: this.article_url(item),
                    className: 'NB-app-link'
                }, gettext('Open article')),
                $.make('a', {
                    href: this.url('knowledge-export') + '?story_hash=' + encodeURIComponent(item.story_hash),
                    className: 'NB-app-link'
                }, gettext('Export Markdown')),
                $.make('span', { className: 'NB-knowledge-anchor-state' },
                    item.anchored ? gettext('Original position saved') : gettext('Text match only')),
                $.make('button', {
                    type: 'button', className: 'NB-knowledge-edit-toggle', 'aria-expanded': 'false'
                }, gettext('Edit'))
            ]);

            var $editor = this.editor_for(item);
            if (this.open_hashes[item.story_hash]) {
                $editor.prop('hidden', false);
                $tools.find('.NB-knowledge-edit-toggle').attr('aria-expanded', 'true').text(gettext('Done'));
            }
            $item.append($head, $tools, this.summary_for(item), $editor);
            return $item;
        },

        toggle_editor: function (e) {
            e.preventDefault();
            var $toggle = $(e.target).closest('.NB-knowledge-edit-toggle');
            var $item = $toggle.closest('.NB-knowledge-item');
            var item = $item.data('item');
            var $editor = $item.find('.NB-knowledge-editor');
            var open = $editor.prop('hidden');
            $editor.prop('hidden', !open);
            $toggle.attr('aria-expanded', open ? 'true' : 'false').text(open ? gettext('Done') : gettext('Edit'));
            if (open) {
                this.open_hashes[item.story_hash] = true;
                $editor.find('.NB-knowledge-note').trigger('focus');
            } else {
                delete this.open_hashes[item.story_hash];
            }
        },

        item_for: function (el) {
            return $(el).closest('.NB-knowledge-item').data('item');
        },

        save_article_note: function (e) {
            e.preventDefault();
            var self = this;
            var $item = $(e.target).closest('.NB-knowledge-item');
            var item = $item.data('item');
            var note = $item.find('.NB-knowledge-note').val();
            this.post(this.url('knowledge-story'), {
                story_hash: item.story_hash,
                note: note,
                expected_updated_at: item.starred_updated
            }).done(function (data) {
                if (!data || data.code !== 1) {
                    self.error($item, data && data.message);
                    return;
                }
                item.note = data.note;
                item.starred_updated = data.starred_updated;
                self.update_summary($item, item);
                self.notice($item, gettext('Note saved.'));
            }).fail(function () {
                self.error($item, gettext('Could not save the note.'));
            });
        },

        save_highlight_note: function (e) {
            e.preventDefault();
            var self = this;
            var $item = $(e.target).closest('.NB-knowledge-item');
            var $block = $(e.target).closest('.NB-knowledge-highlight');
            var item = $item.data('item');
            var highlight = $block.data('highlight');
            var note = $block.find('.NB-knowledge-highlight-note').val();
            this.post(this.url('knowledge-highlights'), JSON.stringify({
                action: 'update',
                story_hash: item.story_hash,
                id: highlight.id,
                note: note,
                expected_updated_at: highlight.updated_at
            })).done(function (data) {
                if (!data || data.code !== 1) {
                    self.error($item, data && data.message);
                    return;
                }
                highlight.note = note;
                self.update_summary($item, item);
                self.notice($item, gettext('Highlight note saved.'));
            }).fail(function () {
                self.error($item, gettext('Could not save the highlight note.'));
            });
        },

        delete_highlight: function (e) {
            e.preventDefault();
            var self = this;
            var $item = $(e.target).closest('.NB-knowledge-item');
            var $block = $(e.target).closest('.NB-knowledge-highlight');
            var item = $item.data('item');
            var highlight = $block.data('highlight');
            if (!window.confirm(gettext('Delete this highlight? The saved story and its notes stay.'))) return;
            this.post(this.url('knowledge-highlights'), JSON.stringify({
                action: 'delete',
                story_hash: item.story_hash,
                id: highlight.id
            })).done(function (data) {
                if (!data || data.code !== 1) {
                    self.error($item, data && data.message);
                    return;
                }
                $block.remove();
                self.load(true);
            }).fail(function () {
                self.error($item, gettext('Could not delete the highlight.'));
            });
        },

        add_tag: function (e) {
            e.preventDefault();
            var self = this;
            var $item = $(e.target).closest('.NB-knowledge-item');
            var item = $item.data('item');
            var tag = $item.find('.NB-knowledge-tag-input').val().trim();
            if (!tag) return;
            this.post(this.url('add-story-tag'), {
                story_hash: item.story_hash,
                tag: tag
            }).done(function (data) {
                if (!data || data.code !== 0) {
                    self.error($item, (data && data.message) || gettext('Could not add the tag.'));
                    return;
                }
                item.tags = data.tags || [];
                self.open_hashes[item.story_hash] = true;
                self.load(true);
            }).fail(function () {
                self.error($item, gettext('Could not add the tag.'));
            });
        },

        remove_tag: function (e) {
            e.preventDefault();
            var self = this;
            var $item = $(e.target).closest('.NB-knowledge-item');
            var item = $item.data('item');
            var tag = $(e.target).closest('.NB-knowledge-tag-remove').data('tag');
            this.post(this.url('remove-story-tag'), {
                story_hash: item.story_hash,
                tag: tag
            }).done(function (data) {
                if (!data || data.code !== 0) {
                    self.error($item, (data && data.message) || gettext('Could not remove the tag.'));
                    return;
                }
                item.tags = data.tags || [];
                self.open_hashes[item.story_hash] = true;
                self.load(true);
            }).fail(function () {
                self.error($item, gettext('Could not remove the tag.'));
            });
        },

        notice: function ($item, message) {
            $item.find('.NB-knowledge-feedback').remove();
            $item.append($.make('p', { className: 'NB-knowledge-feedback' }, message));
        },

        error: function ($item, message) {
            this.notice($item, message || gettext('Something went wrong. Reload and try again.'));
            $item.find('.NB-knowledge-feedback').addClass('NB-error');
        }
    };

    $(function () { Knowledge.init(); });
    NEWSBLUR.Knowledge = Knowledge;
})(jQuery);
