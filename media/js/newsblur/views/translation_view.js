// translation_view.js: article-level AI translation with an explicit original toggle.
//
// R13 replaced the legacy whole-feed DeepLX/Bing path. One click translates the
// current article through /reader/translate/article, preserving paragraph order;
// clicking again restores the exact original HTML without another request.

NEWSBLUR.Views.Translation = Backbone.View.extend({

    el: 'body',

    events: {
        'click .NB-toolbar-translate': 'toggle'
    },

    initialize: function () {
        _.bindAll(this, 'render_button_state');
        this.translated_hash = null;
        this.original_html = null;
        this.loading = false;
        this.listenTo(NEWSBLUR.reader, 'change:active_feed', this.render_button_state);
        this.listenTo(NEWSBLUR.assets.stories, 'change:selected', this.render_button_state);
        this.render_button_state();
        _.defer(this.render_button_state);
    },

    current_story: function () {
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
        var $content = $('.NB-feed-story-content:visible').first();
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

    render_button_state: function () {
        var $button = this.$('.NB-toolbar-translate');
        if (!$button.length) return;
        var story = this.current_story();
        var active = this.is_active();
        if (!active && this.translated_hash) {
            // The reader moved to another story; the stored HTML belongs to the
            // previous article and must never be restored over this one.
            this.translated_hash = null;
            this.original_html = null;
        }
        var label = active ? gettext('Show original') : gettext('Translate');
        $button.toggleClass('NB-active', active)
            .attr('aria-pressed', active ? 'true' : 'false')
            .attr('aria-label', label)
            .toggleClass('NB-hidden', !story);
        $button.find('.NB-toolbar-translate-label').text(label);
    },

    toggle: function (e) {
        if (e) e.preventDefault();
        if (this.loading) return;
        if (this.is_active()) {
            this.restore();
            return;
        }
        this.translate();
    },

    restore: function () {
        var $content = this.detail_content();
        if ($content.length && this.original_html !== null) {
            $content.html(this.original_html);
        }
        this.translated_hash = null;
        this.original_html = null;
        this.render_button_state();
    },

    translate: function () {
        var self = this;
        var story = this.current_story();
        var $content = this.detail_content();
        if (!story || !$content.length) return;
        var hash = story.get('story_hash');
        this.loading = true;
        var $button = this.$('.NB-toolbar-translate').addClass('NB-loading');
        $button.find('.NB-toolbar-translate-label').text(gettext('Translating…'));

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
                if (self.current_story() !== story) return;
                if (self.original_html === null) self.original_html = $content.html();
                self.translated_hash = hash;
                var $translated = $('<div class="NB-ai-translation" dir="auto"></div>');
                if (payload.title) {
                    $translated.append($('<h2 class="NB-ai-translation-title"></h2>').text(payload.title));
                }
                _.each(payload.paragraphs || [], function (paragraph) {
                    $translated.append($('<p></p>').text(paragraph));
                });
                $content.empty().append($translated);
                self.render_button_state();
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

    show_error: function (message) {
        var text = message || gettext('Translation failed. Try again.');
        var $error = $('<div class="NB-ai-translation-error" role="status"></div>').text(text);
        this.detail_content().before($error);
        setTimeout(function () { $error.remove(); }, 5000);
    }
});
