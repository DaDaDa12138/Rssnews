// tts.js: read a story aloud with the browser's own speech synthesis.
//
// No server, no key, no audio files: window.speechSynthesis ships with every
// browser this reader supports. The only work here is chunking — engines cut
// long utterances off at arbitrary points and some refuse anything past a few
// hundred characters — and stopping cleanly when the reader moves on.

NEWSBLUR.tts = {

    speaking_hash: null,

    is_supported: function () {
        return typeof window !== 'undefined' &&
            'speechSynthesis' in window &&
            typeof window.SpeechSynthesisUtterance === 'function';
    },

    // Split on sentence enders in both scripts, then glue sentences into chunks
    // small enough that every engine finishes them.
    chunk: function (text, limit) {
        limit = limit || 220;
        var sentences = String(text || '')
            .replace(/\s+/g, ' ')
            .split(/(?<=[\.\!\?。！？；;])\s+/);
        var chunks = [];
        var current = '';

        for (var i = 0; i < sentences.length; i++) {
            var sentence = sentences[i];
            if (!sentence) continue;
            if (current && (current.length + sentence.length) > limit) {
                chunks.push(current);
                current = '';
            }
            current += (current ? ' ' : '') + sentence;
        }
        if (current) chunks.push(current);
        return chunks;
    },

    story_text: function (story) {
        var $content = $('.NB-feed-story-content').first();
        var body = $content.length ? $content.text() : '';
        var title = story ? (story.get('story_title') || '') : '';
        return $.trim(title + '. ' + body);
    },

    stop: function () {
        if (!this.is_supported()) return;
        window.speechSynthesis.cancel();
        this.speaking_hash = null;
        $('.NB-tts-button').removeClass('NB-active').attr('aria-pressed', 'false')
            .find('.NB-tts-label').text(gettext('Read aloud'));
    },

    toggle: function (story, $button) {
        if (!this.is_supported()) {
            NEWSBLUR.utils.show_message(gettext('This browser cannot read stories aloud.'));
            return;
        }

        var hash = story.get('story_hash');
        if (this.speaking_hash === hash) {
            this.stop();
            return;
        }

        this.stop();

        var text = this.story_text(story);
        if (!text) {
            NEWSBLUR.utils.show_message(gettext('There is no text to read.'));
            return;
        }

        var chunks = this.chunk(text);
        if (!chunks.length) return;

        var self = this;
        this.speaking_hash = hash;
        $button.addClass('NB-active').attr('aria-pressed', 'true')
            .find('.NB-tts-label').text(gettext('Stop reading'));

        var index = 0;
        var speak_next = function () {
            if (self.speaking_hash !== hash) return;
            if (index >= chunks.length) {
                self.stop();
                return;
            }
            var utterance = new SpeechSynthesisUtterance(chunks[index]);
            utterance.rate = 1;
            utterance.onend = function () {
                index += 1;
                speak_next();
            };
            utterance.onerror = function () {
                self.stop();
            };
            window.speechSynthesis.speak(utterance);
        };
        speak_next();
    },

    attach: function (view) {
        var story = view.model;
        var $content = view.$('.NB-feed-story-content');
        if (!$content.length || !story || !this.is_supported()) return;

        view.$('.NB-tts').remove();

        var self = this;
        var $button = $('<button type="button" class="NB-tts-button">')
            .attr('aria-pressed', 'false')
            .append(
                $('<span class="NB-tts-label">').text(gettext('Read aloud'))
            );

        $button.on('click', function (e) {
            e.preventDefault();
            e.stopPropagation();
            self.toggle(story, $button);
        });

        $('<div class="NB-tts">').append($button).insertAfter(
            view.$('.NB-ai-summary').length ? view.$('.NB-ai-summary') : $content.prev()
        );
    }
};
