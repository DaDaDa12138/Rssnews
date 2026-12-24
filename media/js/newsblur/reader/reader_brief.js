// reader_brief.js: a short AI briefing over what is currently unread.
//
// One request, cached on the server for a few hours, rendered in a window the
// reader can skim and close. Nothing is marked read — the brief is a way in, not
// a way through.

NEWSBLUR.ReaderBrief = function (options) {
    var defaults = {
        'onOpen': function () {
            $(window).trigger('resize.simplemodal');
        },
        'width': 620
    };

    this.options = $.extend({}, defaults, options);
    this.model = NEWSBLUR.assets;
    this.scope = NEWSBLUR.reader.active_feed || 'river:';
    this.runner();
};

NEWSBLUR.ReaderBrief.prototype = new NEWSBLUR.Modal;
NEWSBLUR.ReaderBrief.prototype.constructor = NEWSBLUR.ReaderBrief;

_.extend(NEWSBLUR.ReaderBrief.prototype, {

    runner: function () {
        this.make_modal();
        this.open_modal();
        this.fetch(false);
    },

    make_modal: function () {
        var self = this;

        this.$body = $.make('div', { className: 'NB-brief-body' }, [
            $.make('div', { className: 'NB-loading' })
        ]);

        this.$refresh = $.make('button', { type: 'button', className: 'NB-modal-submit-button NB-brief-refresh' }, gettext('Regenerate'));
        this.$refresh.on('click', function (e) {
            e.preventDefault();
            self.fetch(true);
        });

        this.$modal = $.make('div', { className: 'NB-modal NB-modal-brief' }, [
            $.make('h2', { className: 'NB-modal-title' }, [
                $.make('div', { className: 'NB-icon' }),
                gettext('Today’s brief'),
                $.make('div', { className: 'NB-icon-dropdown' })
            ]),
            $.make('div', { className: 'NB-modal-subtitle' },
                gettext('A summary of what is unread in the current view.')),
            this.$body,
            $.make('div', { className: 'NB-modal-submit' }, [this.$refresh])
        ]);
    },

    fetch: function (refresh) {
        var self = this;
        if (this.fetching) return;
        this.fetching = true;
        this.$body.empty().append($.make('div', { className: 'NB-loading' }));
        this.$refresh.prop('disabled', true);

        $.ajax({
            url: NEWSBLUR.URLs['ai-brief'],
            type: 'POST',
            dataType: 'json',
            contentType: 'application/json',
            data: JSON.stringify({ scope: String(this.scope), refresh: !!refresh }),
            success: function (response) {
                self.fetching = false;
                self.$refresh.prop('disabled', false);
                if (response && response.code === 1) {
                    var $text = $.make('div', { className: 'NB-brief-text' });
                    // Same renderer as the summary panel, so [[entities]] become marks
                    // instead of showing their brackets.
                    NEWSBLUR.ai_summary.render_into($text, response.brief);
                    self.$body.empty().append($text);
                    self.$body.append($.make('div', { className: 'NB-brief-meta' },
                        interpolate(gettext('Built from %(count)s unread stories'), { count: response.count }, true)));
                } else {
                    self.$body.empty().append($.make('div', { className: 'NB-brief-empty' },
                        (response && response.message) || gettext('Could not build a brief.')));
                }
            },
            error: function () {
                self.fetching = false;
                self.$refresh.prop('disabled', false);
                self.$body.empty().append($.make('div', { className: 'NB-brief-empty' },
                    gettext('Could not build a brief.')));
            }
        });
    }
});
