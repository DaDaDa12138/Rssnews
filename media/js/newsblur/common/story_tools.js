// story_tools.js: keep secondary article actions behind one disclosure.
// Read aloud, clipboard export and list export are useful but not primary
// reading actions; grouping them keeps the AI summary and story body in front.
NEWSBLUR.story_tools = {
    attach: function (view) {
        var $tts = view.$('.NB-tts');
        var $export = view.$('.NB-export');
        if (!$tts.length && !$export.length) return;

        var $button = view.$('.NB-story-more-toggle');
        if (!$button.length) {
            $button = $('<button type="button" class="NB-story-more-toggle"></button>')
                .text(gettext('More actions'))
                .attr('aria-expanded', 'false');
            $button.insertBefore($tts.length ? $tts : $export);
        }
        var $tools = $tts.add($export).addClass('NB-story-tools-hidden');
        $button.off('click.NBStoryTools').on('click.NBStoryTools', function (e) {
            e.preventDefault();
            e.stopPropagation();
            var open = $button.attr('aria-expanded') !== 'true';
            $button.attr('aria-expanded', open ? 'true' : 'false');
            $button.text(open ? gettext('Fewer actions') : gettext('More actions'));
            $tools.toggleClass('NB-story-tools-hidden', !open);
        });
    }
};
