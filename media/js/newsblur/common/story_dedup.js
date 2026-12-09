/**
 * Story de-duplication (F1).
 *
 * The same article routinely arrives through several feeds (a site's own feed,
 * an aggregator, a Telegram mirror). The reader keeps every copy — that is the
 * right call for unread counts and search — but the titles list should show one
 * row per story with a badge saying how many other sources carried it.
 *
 * Matching is deliberately conservative: normalised title + same calendar day.
 * Anything looser starts swallowing genuinely different posts that share a
 * generic headline ("Weekly roundup", "Links for March").
 */
NEWSBLUR.story_dedup = {

    // Words that carry no signal in a headline and differ across mirrors.
    STRIP_PATTERNS: [
        /^\s*\[[^\]]{1,12}\]\s*/,
        /^\s*【[^】]{1,12}】\s*/,
        /\s*[-–—|·]\s*[^-–—|·]{1,24}$/
    ],

    normalize_title: function (title) {
        var text = $.trim(title || '');
        if (!text) return '';

        _.each(this.STRIP_PATTERNS, function (pattern) {
            text = text.replace(pattern, '');
        });

        return text
            .toLowerCase()
            .replace(/[\s\u3000]+/g, '')
            .replace(/[!-~]/g, function (ch) {
                // keep latin letters and digits, drop the punctuation
                return /[a-z0-9]/.test(ch) ? ch : '';
            })
            .replace(/[，。！？、；：“”‘’（）《》【】…—·,\.!\?;:'"\(\)\[\]<>]/g, '');
    },

    day_key: function (story) {
        var date = story.get('story_date');
        if (!date) return '';
        var parsed = new Date(date);
        if (isNaN(parsed.getTime())) return '';
        return parsed.getFullYear() + '-' + (parsed.getMonth() + 1) + '-' + parsed.getDate();
    },

    key: function (story) {
        var title = this.normalize_title(story.get('story_title'));
        // Short titles ("Links", "Q&A") are too ambiguous to merge on.
        if (title.length < 12) return '';
        return title + '@' + this.day_key(story);
    },

    // Returns { primary: {key: story}, duplicates: {story_hash: key} }.
    group: function (stories) {
        var primaries = {};
        var duplicates = {};

        _.each(stories, function (story) {
            var key = NEWSBLUR.story_dedup.key(story);
            if (!key) return;

            var primary = primaries[key];
            if (!primary) {
                primaries[key] = story;
                return;
            }
            if (primary.get('story_feed_id') == story.get('story_feed_id') &&
                primary.get('story_hash') == story.get('story_hash')) {
                return;
            }
            duplicates[story.get('story_hash')] = key;
        });

        return { primaries: primaries, duplicates: duplicates };
    }
};
