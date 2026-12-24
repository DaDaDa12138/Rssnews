// translation_view.js: article-level AI translation with structured blocks.
//
// R14 replaced the flat paragraph request with a job. Short articles finish in the
// POST; long articles return a job id and this view polls it. The original article
// HTML is kept untouched until a result exists, and the original/translated/bilingual
// toggle only re-renders the stored result: it never calls the model again.

NEWSBLUR.Views.Translation = Backbone.View.extend({

    el: 'body',

    events: {
        'click .NB-story-translate': 'toggle',
        'click .NB-ai-translation-mode': 'set_mode',
        'click .NB-ai-translation-retry': 'retry',
        'click .NB-ai-translation-cancel': 'cancel'
    },

    initialize: function () {
        _.bindAll(this, 'render_button_state', 'poll');
        this.translated_hash = null;
        this.original_html = null;
        this.job = null;
        this.mode = 'translated';
        this.showing_original = false;
        this.loading = false;
        this.poll_timer = null;
        this.poll_job_id = null;
        this.listenTo(NEWSBLUR.reader, 'change:active_feed', this.render_button_state);
        this.listenTo(NEWSBLUR.assets.stories, 'change:selected', this.render_button_state);
        this.render_button_state();
        _.defer(this.render_button_state);
    },

    current_story: function () {
        // The visible article body is authoritative. active_story can lag
        // behind a deep link or a fast row switch, and the side pane can hold
        // an AI summary for another story. Only the summary inside the visible
        // body is safe to bind to.
        // The selected article owns the translation. In split view several
        // story bodies are visible; the first one in DOM order is not the one
        // the reader is looking at.
        var $selected = $('.NB-feed-story.NB-selected').first();
        var hash = $selected.find('.NB-ai-summary[data-story-hash]').first().attr('data-story-hash');
        if (!hash) {
            var $content = $('.NB-feed-story-content:visible').first();
            hash = $content.find('.NB-ai-summary[data-story-hash]').first().attr('data-story-hash');
        }
        if (!hash) {
            hash = $('.NB-ai-summary[data-story-hash]:visible').first().attr('data-story-hash');
        }
        if (hash && NEWSBLUR.assets.stories.get_by_story_hash) {
            var displayed = NEWSBLUR.assets.stories.get_by_story_hash(hash);
            if (displayed) return displayed;
        }
        if (NEWSBLUR.reader.active_story) return NEWSBLUR.reader.active_story;
        return NEWSBLUR.assets.stories.find(function (model) {
            return model.get('selected');
        });
    },

    detail_content: function () {
        // Only the article body is swapped. The container also holds the AI
        // summary panel, the expander and the side options; replacing the whole
        // container destroyed their event handlers and made the summary button
        // dead after one translation toggle.
        var $content = $('.NB-feed-story.NB-selected .NB-feed-story-content:visible').first();
        if (!$content.length) $content = $('.NB-feed-story-content:visible').first();
        if ($content.length) return $content;
        var story = this.current_story();
        if (story && story.story_detail_view) {
            return story.story_detail_view.$('.NB-feed-story-content').first();
        }
        return $();
    },

    is_active: function () {
        var story = this.current_story();
        return !!(story && this.translated_hash === story.get('story_hash'));
    },

    stop_poll: function () {
        if (this.poll_timer) clearTimeout(this.poll_timer);
        this.poll_timer = null;
        this.poll_job_id = null;
    },

    render_button_state: function () {
        var $button = this.$('.NB-story-translate');
        if (!$button.length) return;
        var story = this.current_story();
        var active = this.is_active();
        if (!active && this.translated_hash && story && this.translated_hash !== story.get('story_hash')) {
            // The reader moved to another story; the stored HTML belongs to the
            // previous article and must never be restored over this one.
            this.stop_poll();
            this.translated_hash = null;
            this.original_html = null;
            this.job = null;
            this.showing_original = false;
        }
        var label = active
            ? (this.showing_original ? gettext('Show translation') : gettext('Show original'))
            : gettext('Translate');
        $button.toggleClass('NB-active', active)
            .attr('aria-pressed', active ? 'true' : 'false')
            .attr('aria-label', label)
            .toggleClass('NB-hidden', !story);
        $button.find('.NB-story-translate-label').text(label);
    },

    // story_detail_view.js attaches handlers after rendering the selected story.
    // Re-apply a finished translation for that same story, but never leak the
    // previous article's result onto a different one.
    translate_story: function ($el) {
        var story = this.current_story();
        if (!story) return;
        if (this.translated_hash && this.translated_hash !== story.get('story_hash')) {
            this.stop_poll();
            this.translated_hash = null;
            this.original_html = null;
            this.job = null;
            this.showing_original = false;
        }
        this.render_button_state();
        if (this.is_active() && this.job && !this.showing_original) {
            this.render_job(this.job);
        }
    },

    toggle: function (e) {
        if (e) e.preventDefault();
        if (this.loading) return;
        if (this.is_active()) {
            if (this.showing_original && this.job) {
                this.render_job(this.job);
            } else {
                this.restore();
            }
            return;
        }
        this.translate();
    },

    restore: function () {
        var $content = this.detail_content();
        if ($content.length && this.original_html !== null) {
            $content.html(this.original_html);
        }
        this.stop_poll();
        this.showing_original = true;
        this.render_button_state();
    },

    set_mode: function (e) {
        if (e) e.preventDefault();
        var mode = $(e.currentTarget).data('mode');
        if (mode !== 'translated' && mode !== 'bilingual') return;
        this.mode = mode;
        if (this.job) this.render_job(this.job);
    },

    translate: function () {
        var self = this;
        var story = this.current_story();
        var $content = this.detail_content();
        if (!story || !$content.length) return;
        var hash = story.get('story_hash');
        this.loading = true;
        var $button = this.$('.NB-story-translate').addClass('NB-loading');
        $button.find('.NB-story-translate-label').text(gettext('Translating…'));

        $.ajax({
            url: NEWSBLUR.URLs['translate-article'],
            type: 'POST',
            contentType: 'application/json',
            dataType: 'json',
            headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
            data: JSON.stringify({story_hash: hash}),
            success: function (payload) {
                if (!payload || payload.code !== 1) {
                    self.show_error(payload && payload.message);
                    return;
                }
                var current = self.current_story();
                if (!current || current.get('story_hash') !== (payload.job && payload.job.story_hash)) return;
                self.job = payload.job;
                if (payload.job && (payload.job.status === 'pending' || payload.job.status === 'running')) {
                    self.show_progress(payload.job);
                    self.poll_job_id = payload.job_id;
                    self.poll();
                } else {
                    self.render_job(payload.job);
                }
            },
            error: function () {
                self.show_error(gettext('Translation failed. Try again.'));
            },
            complete: function () {
                self.loading = false;
                $button.removeClass('NB-loading');
                self.render_button_state();
            }
        });
    },

    poll: function () {
        var self = this;
        var story = this.current_story();
        if (!story || !this.poll_job_id) return;
        if (story.get('story_hash') !== (this.job && this.job.story_hash)) {
            this.stop_poll();
            return;
        }
        var url = NEWSBLUR.URLs['translation-job'].replace('{job_id}', this.poll_job_id);
        $.getJSON(url, function (payload) {
            if (!payload || payload.code !== 1) {
                self.show_error(payload && payload.message);
                self.stop_poll();
                return;
            }
            var current = self.current_story();
            if (!current || current.get('story_hash') !== (payload.job && payload.job.story_hash)) {
                self.stop_poll();
                return;
            }
            self.job = payload.job;
            if (payload.job.status === 'done' || payload.job.status === 'partial' || payload.job.status === 'error') {
                self.stop_poll();
                self.render_job(payload.job);
            } else {
                self.show_progress(payload.job);
                self.poll_timer = setTimeout(self.poll, 1400);
            }
        }).fail(function () {
            self.show_error(gettext('Translation failed. Try again.'));
            self.stop_poll();
        });
    },

    show_progress: function (job) {
        var done = (job && job.translated_blocks) || 0;
        var total = (job && job.total_blocks) || 0;
        var $content = this.detail_content();
        var $progress = $content.find('.NB-ai-translation-progress');
        if (!$progress.length) {
            $progress = $('<div class="NB-ai-translation-progress" role="status"></div>').prependTo($content);
        }
        $progress.text(gettext('Translating…') + ' ' + done + '/' + total);
        this.$('.NB-story-mobile-translate').attr('aria-busy', 'true');
        this.$('.NB-story-translate-label').text(
            total ? gettext('Translating…') + ' ' + done + '/' + total : gettext('Translating…')
        );
        var $content = this.detail_content();
        if (!$content.length) return;
        var $banner = $content.find('.NB-ai-translation-progress');
        if (!$banner.length) {
            $banner = $('<div class="NB-ai-translation-progress" role="status"></div>');
            $content.prepend($banner);
        }
        $banner.text(total ? gettext('Translating…') + ' ' + done + '/' + total : gettext('Translating…'));
    },

    retry: function (e) {
        if (e) e.preventDefault();
        var self = this;
        if (!this.job || !this.job.id) return;
        $.ajax({
            url: NEWSBLUR.URLs['translation-retry'].replace('{job_id}', this.job.id),
            type: 'POST',
            contentType: 'application/json',
            dataType: 'json',
            headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
            data: '{}',
            success: function (payload) {
                if (!payload || payload.code !== 1) {
                    self.show_error(payload && payload.message);
                    return;
                }
                self.job = payload.job;
                self.poll_job_id = payload.job.id;
                self.show_progress(payload.job);
                self.poll();
            }
        });
    },

    cancel: function (e) {
        if (e) e.preventDefault();
        var self = this;
        if (!this.job || !this.job.id) return;
        $.ajax({
            url: NEWSBLUR.URLs['translation-cancel'].replace('{job_id}', this.job.id),
            type: 'POST',
            contentType: 'application/json',
            dataType: 'json',
            headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
            data: '{}',
            success: function (payload) {
                if (payload && payload.code === 1) {
                    self.stop_poll();
                    self.show_error(gettext('Translation cancelled.'));
                }
            }
        });
    },

    render_job: function (job) {
        this.detail_content().find('.NB-ai-translation-progress').remove();
        this.$('.NB-story-mobile-translate').removeAttr('aria-busy');
        var story = this.current_story();
        if (!job || !story || job.story_hash !== story.get('story_hash')) return;
        var result = job.result || {};
        var blocks = result.blocks || [];
        if (!blocks.length) {
            this.show_error(job.error || gettext('Translation failed. Try again.'));
            return;
        }
        var $content = this.detail_content();
        if (!$content.length) return;
        if (this.original_html === null) this.original_html = $content.html();
        this.job = job;
        this.translated_hash = story.get('story_hash');
        this.showing_original = false;
        $content.find('.NB-ai-translation-progress').remove();
        var $translated = $('<div class="NB-ai-translation" dir="auto"></div>');
        $translated.append(this.render_head(job, result));
        $translated.append(this.render_blocks(blocks, result));
        $content.empty().append($translated);
        this.render_button_state();
    },

    render_head: function (job, result) {
        var $head = $('<div class="NB-ai-translation-head"></div>');
        var title = result.title || result.source_title || '';
        if (title) $head.append($('<h2 class="NB-ai-translation-title"></h2>').text(title));
        var $meta = $('<div class="NB-ai-translation-meta"></div>');
        var $modes = $('<div class="NB-ai-translation-modes" role="group"></div>');
        var self = this;
        _.each([['translated', gettext('Translation')], ['bilingual', gettext('Bilingual')]], function (pair) {
            var $button = $('<button type="button" class="NB-ai-translation-mode"></button>')
                .attr('data-mode', pair[0])
                .attr('aria-pressed', self.mode === pair[0] ? 'true' : 'false')
                .toggleClass('NB-active', self.mode === pair[0])
                .text(pair[1]);
            $modes.append($button);
        });
        $meta.append($modes);
        if (job.status === 'partial') {
            $meta.append($('<span class="NB-ai-translation-warning"></span>').text(gettext('Some blocks could not be translated.')));
            $meta.append($('<button type="button" class="NB-ai-translation-retry"></button>').text(gettext('Retry missing blocks')));
        }
        if (job.status === 'running' || job.status === 'pending') {
            $meta.append($('<button type="button" class="NB-ai-translation-cancel"></button>').text(gettext('Cancel')));
        }
        $head.append($meta);
        return $head;
    },

    render_blocks: function (blocks, result) {
        var $wrap = $('<div class="NB-ai-translation-body"></div>');
        var self = this;
        var last_list = null;
        _.each(blocks, function (block) {
            var type = block.type || 'paragraph';
            var translated = block.translated_text || '';
            var missing = !translated && type !== 'code';
            var text = translated || block.text || '';
            var $block;
            if (type === 'heading') {
                var level = Math.min(6, Math.max(1, parseInt(block.level, 10) || 2));
                $block = $('<h' + level + '></h' + level + '>').text(text);
                last_list = null;
            } else if (type === 'list_item') {
                if (!last_list) {
                    last_list = $('<ul class="NB-ai-translation-list"></ul>');
                    $wrap.append(last_list);
                }
                $block = $('<li></li>').text(text);
            } else if (type === 'quote') {
                $block = $('<blockquote></blockquote>').text(text);
                last_list = null;
            } else if (type === 'code') {
                $block = $('<pre class="NB-ai-translation-code"></pre>').append($('<code></code>').text(text));
                last_list = null;
            } else if (type === 'table_row') {
                var $table = $('<table class="NB-ai-translation-table"><tbody><tr></tr></tbody></table>');
                _.each(block.cells || [text], function (cell) {
                    $table.find('tr').append($('<td></td>').text(cell));
                });
                $block = $table;
                last_list = null;
            } else {
                $block = $('<p></p>').text(text);
                last_list = null;
            }
            if (missing) $block.addClass('NB-ai-translation-missing').attr('title', gettext('Not translated'));
            if (self.mode === 'bilingual' && type !== 'code' && type !== 'table_row') {
                $block.append($('<div class="NB-ai-translation-original"></div>').text(block.text || ''));
            }
            if (block.links && block.links.length) {
                var $links = $('<div class="NB-ai-translation-links"></div>');
                _.each(block.links, function (link) {
                    if (!/^https?:\/\//i.test(link.href || '') && !/^\//.test(link.href || '')) return;
                    $links.append($('<a rel="noopener noreferrer" target="_blank"></a>')
                        .attr('href', link.href).text(link.text || link.href));
                });
                if ($links.children().length) $block.append($links);
            }
            if (block.images && block.images.length) {
                _.each(block.images, function (image) {
                    if (!/^https?:\/\//i.test(image.src || '') && !/^\//.test(image.src || '')) return;
                    var $figure = $('<figure class="NB-ai-translation-figure"></figure>');
                    $figure.append($('<img loading="lazy">').attr('src', image.src).attr('alt', image.alt || ''));
                    if (image.alt) $figure.append($('<figcaption></figcaption>').text(image.alt));
                    $block.append($figure);
                });
            }
            if (type === 'list_item') last_list.append($block);
            else $wrap.append($block);
        });
        return $wrap;
    },

    show_error: function (message) {
        var text = message || gettext('Translation failed. Try again.');
        var $error = $('<div class="NB-ai-translation-error" role="status"></div>').text(text);
        this.detail_content().before($error);
        setTimeout(function () { $error.remove(); }, 6000);
    }
});
