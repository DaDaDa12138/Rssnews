// ai_summary.js: one button per story, three lengths, one cached paragraph each.
//
// Summaries live on the server keyed by (story hash, style), so re-opening a story
// or flipping between lengths is instant and costs nothing. The button only appears
// when the deployment has an AI endpoint configured — the server answers
// "AI summaries are not configured" otherwise, and the reader should not advertise
// a button that cannot work.

NEWSBLUR.ai_summary = {

    CACHE: {},

    STYLES: [
        { key: 'short', label: gettext('One line') },
        { key: 'brief', label: pgettext('summary length', 'Brief') },
        { key: 'detailed', label: pgettext('summary length', 'Detailed') }
    ],

    STYLE_KEY: 'nb-ai-style',

    style: function () {
        var saved = null;
        try {
            saved = window.localStorage.getItem(this.STYLE_KEY);
        } catch (e) {
            saved = null;
        }
        for (var i = 0; i < this.STYLES.length; i++) {
            if (this.STYLES[i].key === saved) return saved;
        }
        return 'brief';
    },

    set_style: function (style) {
        try {
            window.localStorage.setItem(this.STYLE_KEY, style);
        } catch (e) {
            // Private mode: the choice just does not survive a reload.
        }
    },

    cache_key: function (story_hash, style) {
        return story_hash + ':' + style;
    },

    // The detailed length ends with "• " lines. Everything else is paragraphs.
    // Escaped by hand because the text comes back from a model.
    render_into: function ($el, text) {
        $el.empty().removeClass('NB-loading');
        var lines = String(text).split(/\n/);
        var $list = null;

        function escape(line) {
            return $('<div>').text(line).html();
        }

        // The prompts ask the model to wrap people, organisations and numbers in
        // [[double brackets]]. Anything left unmarked still gets numbers highlighted,
        // so a model that ignores the instruction does not lose the styling.
        function decorate(escaped) {
            var marked = escaped.replace(/\[\[([^\[\]]{1,60})\]\]/g, function (m, inner) {
                if (inner.charAt(0) === '#') return '';
                var cls = 'NB-ai-entity' + (/\d/.test(inner) ? ' NB-ai-entity-num' : '');
                return '<mark class="' + cls + '">' + inner + '</mark>';
            });
            if (marked.indexOf('NB-ai-entity') !== -1) return marked;
            return marked.replace(
                /(\d[\d,.]*\s*(?:%|％|亿|万|千|美元|元|日元|欧元|倍|家|人|条|个|辆|吨|兆))/g,
                '<mark class="NB-ai-entity NB-ai-entity-num">$1</mark>'
            );
        }

        _.each(lines, function (line) {
            var trimmed = line.replace(/\s+$/, '');
            var bullet = trimmed.match(/^\s*[•\-*]\s+(.*)$/);
            if (bullet) {
                if (!$list) {
                    $list = $('<ul class="NB-ai-summary-points">').appendTo($el);
                }
                $list.append($('<li>').html(decorate(escape(bullet[1]))));
                return;
            }
            $list = null;
            if (!trimmed) return;
            $el.append($('<div class="NB-ai-summary-p">').html(decorate(escape(trimmed))));
        });
        return $el;
    },

    attach: function (view) {
        var story = view.model;
        var $content = view.$('.NB-feed-story-content');
        if (!$content.length || !story) return;

        view.$('.NB-ai-summary').remove();

        var $panel = $('<div class="NB-ai-summary">')
            .attr('data-story-hash', story.get('story_hash'));

        var $button = $('<button type="button" class="NB-ai-summary-button">')
            .attr('aria-expanded', 'false')
            .text(gettext('AI summary'));

        var $body = $('<div class="NB-ai-summary-body" hidden>');
        var $foot = $('<div class="NB-ai-summary-foot" hidden>');
        var $tabs = $('<div class="NB-ai-summary-styles" role="group">')
            .attr('aria-label', gettext('Summary length'));
        var $again = $('<button type="button" class="NB-ai-summary-again">')
            .attr('title', gettext('Ask the model again'))
            .text(gettext('Regenerate'));

        var self = this;
        var story_hash = story.get('story_hash');
        var current = this.style();
        var $style_buttons = {};

        _.each(this.STYLES, function (option) {
            var $tab = $('<button type="button" class="NB-ai-summary-style">')
                .attr('data-style', option.key)
                .attr('aria-pressed', 'false')
                .text(option.label);
            $style_buttons[option.key] = $tab;
            $tabs.append($tab);
        });

        $foot.append($tabs, $again);
        $panel.append($button, $body, $foot);
        $content.before($panel);

        function paint_style() {
            _.each($style_buttons, function ($tab, key) {
                var on = key === current;
                $tab.toggleClass('NB-active', on).attr('aria-pressed', on ? 'true' : 'false');
            });
        }

        function show_cached() {
            var cached = self.CACHE[self.cache_key(story_hash, current)];
            if (!cached) return false;
            self.render_into($body, cached).removeAttr('hidden');
            $foot.removeAttr('hidden');
            $again.show();
            return true;
        }

        function request(force) {
            var style = current;
            var key = self.cache_key(story_hash, style);
            var stale = false;

            $button.addClass('NB-loading').prop('disabled', true);
            $again.prop('disabled', true);
            $body.removeAttr('hidden').addClass('NB-loading').text(gettext('Summarizing…'));
            $foot.removeAttr('hidden');

            $.ajax({
                url: NEWSBLUR.URLs['ai-summarize'],
                type: 'POST',
                dataType: 'json',
                contentType: 'application/json',
                data: JSON.stringify({ story_hash: story_hash, style: style, refresh: !!force }),
                success: function (response) {
                    $button.removeClass('NB-loading').prop('disabled', false);
                    $again.prop('disabled', false);
                    $body.removeClass('NB-loading');

                    // The reader may have flipped length while this was in flight.
                    if (style !== current) {
                        if (response && response.code === 1) {
                            self.CACHE[key] = response.summary;
                        }
                        return;
                    }

                    if (response && response.code === 1) {
                        self.CACHE[key] = response.summary;
                        self.render_into($body, response.summary);
                        $button.addClass('NB-active').attr('aria-expanded', 'true');
                        $again.show();
                    } else {
                        $body.text((response && response.message) || gettext('Could not summarize this story.')).removeClass('NB-loading');
                        $again.hide();
                    }
                },
                error: function () {
                    $button.removeClass('NB-loading').prop('disabled', false);
                    $again.prop('disabled', false);
                    $body.removeClass('NB-loading').text(gettext('Could not summarize this story.'));
                    $again.hide();
                }
            });
        }

        paint_style();

        $button.on('click', function (e) {
            e.preventDefault();
            e.stopPropagation();

            if ($button.hasClass('NB-active')) {
                $body.attr('hidden', 'hidden');
                $foot.attr('hidden', 'hidden');
                $button.removeClass('NB-active').attr('aria-expanded', 'false');
                return;
            }

            $button.addClass('NB-active').attr('aria-expanded', 'true');
            if (!show_cached()) request(false);
        });

        $tabs.on('click', '.NB-ai-summary-style', function (e) {
            e.preventDefault();
            e.stopPropagation();

            var style = $(this).attr('data-style');
            if (!style || style === current) return;
            current = style;
            self.set_style(style);
            paint_style();
            $button.addClass('NB-active').attr('aria-expanded', 'true');
            if (!show_cached()) request(false);
        });

        // Regenerate: same endpoint with refresh, so the server drops the cached row
        // for this hash and length and asks the model again.
        $again.on('click', function (e) {
            e.preventDefault();
            e.stopPropagation();
            request(true);
        });
    }
};
