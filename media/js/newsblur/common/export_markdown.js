// export_markdown.js: hand a story (or the current list) to the clipboard or a file.
//
// The point is not a perfect HTML to Markdown converter — it is that whatever you
// copy pastes into a note, a chat, or a mail without carrying the reader's markup
// along. Anything the converter does not understand is dropped rather than dumped
// as raw tags.

NEWSBLUR.exporter = {

    // ---- HTML to Markdown -------------------------------------------------

    html_to_markdown: function (html) {
        var $html = $('<div>').html(html || '');

        $html.find('script, style, noscript, iframe').remove();
        $html.find('br').replaceWith('\n');
        $html.find('h1,h2,h3,h4,h5,h6').each(function () {
            var level = parseInt(this.tagName.substring(1), 10);
            $(this).replaceWith('\n' + new Array(level + 1).join('#') + ' ' + $(this).text().trim() + '\n\n');
        });
        $html.find('p').each(function () {
            $(this).replaceWith($(this).text().trim() + '\n\n');
        });
        $html.find('li').each(function () {
            $(this).replaceWith('- ' + $(this).text().trim() + '\n');
        });
        $html.find('blockquote').each(function () {
            var lines = $(this).text().trim().split('\n');
            $(this).replaceWith('\n' + _.map(lines, function (line) { return '> ' + line; }).join('\n') + '\n\n');
        });
        $html.find('pre').each(function () {
            $(this).replaceWith('\n```\n' + $(this).text().replace(/\n$/, '') + '\n```\n\n');
        });
        $html.find('a').each(function () {
            var href = $(this).attr('href');
            var text = $(this).text().trim();
            if (!href || !text || href.indexOf('javascript:') === 0) {
                $(this).replaceWith(text);
            } else {
                $(this).replaceWith('[' + text + '](' + href + ')');
            }
        });
        $html.find('img').each(function () {
            var src = $(this).attr('src');
            var alt = $(this).attr('alt') || '';
            $(this).replaceWith(src ? '![' + alt + '](' + src + ')' : '');
        });
        $html.find('strong,b').each(function () { $(this).replaceWith('**' + $(this).text() + '**'); });
        $html.find('em,i').each(function () { $(this).replaceWith('*' + $(this).text() + '*'); });

        return $html.text()
            .replace(/[ \t]+\n/g, '\n')
            .replace(/\n{3,}/g, '\n\n')
            .trim();
    },

    story_markdown: function (story) {
        var title = story.get('story_title') || '';
        var url = story.get('story_permalink') || '';
        var feed = NEWSBLUR.assets.get_feed(story.get('story_feed_id'));
        var feed_title = feed ? feed.get('feed_title') : '';
        var date = story.formatted_long_date ? story.formatted_long_date() : (story.get('story_date') || '');
        var body = this.html_to_markdown(story.get('story_content') || '');

        var lines = ['# ' + title, ''];
        lines.push('> ' + [feed_title, date].filter(Boolean).join(' · '));
        if (url) lines.push('>', '> ' + url);
        lines.push('');
        if (body) lines.push(body);

        return lines.join('\n').replace(/\n{3,}/g, '\n\n').trim() + '\n';
    },

    // ---- clipboard / file -------------------------------------------------

    copy: function (text, label) {
        var done = function () {
            NEWSBLUR.utils.show_message(label || gettext('Copied to the clipboard'));
        };
        var fallback = function () {
            var $area = $('<textarea>').val(text).css({ position: 'fixed', top: '-1000px' }).appendTo('body');
            $area[0].select();
            try {
                document.execCommand('copy');
                done();
            } catch (e) {
                NEWSBLUR.utils.show_message(gettext('Could not copy to the clipboard'));
            }
            $area.remove();
        };

        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(text).then(done, fallback);
        } else {
            fallback();
        }
    },

    copy_story: function (story) {
        this.copy(this.story_markdown(story), gettext('Story copied as Markdown'));
    },

    download_list: function (stories, name) {
        var rows = _.map(stories, function (story) {
            var feed = NEWSBLUR.assets.get_feed(story.get('story_feed_id'));
            return {
                title: story.get('story_title'),
                url: story.get('story_permalink'),
                feed: feed ? feed.get('feed_title') : null,
                date: story.get('story_date'),
                authors: story.get('story_authors'),
                content: NEWSBLUR.exporter.html_to_markdown(story.get('story_content') || '')
            };
        });

        var blob = new Blob([JSON.stringify(rows, null, 2)], { type: 'application/json' });
        var link = document.createElement('a');
        link.href = URL.createObjectURL(blob);
        link.download = (name || 'newsblur-export') + '-' + new Date().toISOString().slice(0, 10) + '.json';
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        setTimeout(function () { URL.revokeObjectURL(link.href); }, 2000);
    }
};

// Attach the two export buttons next to the story actions.
NEWSBLUR.exporter.attach = function (view) {
    var story = view.model;
    var $content = view.$('.NB-feed-story-content');
    if (!$content.length || !story) return;

    view.$('.NB-export').remove();

    var self = this;
    var $copy = $('<button type="button" class="NB-export-button">')
        .text(gettext('Copy as Markdown'))
        .on('click', function (e) {
            e.preventDefault();
            e.stopPropagation();
            self.copy_story(story);
        });

    var $download = $('<button type="button" class="NB-export-button">')
        .text(gettext('Download list as JSON'))
        .on('click', function (e) {
            e.preventDefault();
            e.stopPropagation();
            self.download_list(NEWSBLUR.assets.stories.models, 'newsblur-list');
        });

    var $wrap = $('<div class="NB-export">').append($copy, $download);
    var $anchor = view.$('.NB-tts').length ? view.$('.NB-tts') :
        (view.$('.NB-ai-summary').length ? view.$('.NB-ai-summary') : $content.prev());
    $wrap.insertAfter($anchor);
};
