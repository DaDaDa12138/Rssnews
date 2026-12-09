// reader_feed_health.js: one window listing the subscriptions that stopped working.
//
// The reader already knows which feeds failed — the server keeps errors_since_good
// and last_story_date — but nothing surfaced them. This is the surface: sorted worst
// first, with the two numbers that separate a quiet site from a broken one.

NEWSBLUR.ReaderFeedHealth = function (options) {
    var defaults = {
        'onOpen': function () {
            $(window).trigger('resize.simplemodal');
        },
        'width': 640
    };

    this.options = $.extend({}, defaults, options);
    this.model = NEWSBLUR.assets;
    this.runner();
};

NEWSBLUR.ReaderFeedHealth.prototype = new NEWSBLUR.Modal;
NEWSBLUR.ReaderFeedHealth.prototype.constructor = NEWSBLUR.ReaderFeedHealth;

_.extend(NEWSBLUR.ReaderFeedHealth.prototype, {

    runner: function () {
        this.make_modal();
        this.open_modal();
        this.fetch();
    },

    make_modal: function () {
        this.$modal = $.make('div', { className: 'NB-modal NB-modal-feed-health' }, [
            $.make('h2', { className: 'NB-modal-title' }, [
                $.make('div', { className: 'NB-icon' }),
                gettext('Feed health'),
                $.make('div', { className: 'NB-icon-dropdown' })
            ]),
            $.make('div', { className: 'NB-modal-subtitle' },
                gettext('Subscriptions that keep failing or have gone quiet.')),
            this.$body = $.make('div', { className: 'NB-feed-health-body' }, [
                $.make('div', { className: 'NB-loading' })
            ])
        ]).append(this.$body);

        this.$modal.on('click', '.NB-feed-health-row', function (e) {
            e.preventDefault();
            var feed_id = parseInt($(this).attr('data-feed-id'), 10);
            if (!feed_id) return;
            $.modal.close();
            NEWSBLUR.reader.open_feed(feed_id);
        });
    },

    fetch: function () {
        var self = this;
        $.ajax({
            url: NEWSBLUR.URLs['feed-health'],
            type: 'GET',
            dataType: 'json',
            success: function (response) {
                if (response && response.code === 1) {
                    self.render_rows(response);
                } else {
                    self.$body.empty().append($('<div class="NB-feed-health-empty">')
                        .text(gettext('Could not read feed health.')));
                }
            },
            error: function () {
                self.$body.empty().append($('<div class="NB-feed-health-empty">')
                    .text(gettext('Could not read feed health.')));
            }
        });
    },

    render_rows: function (response) {
        var self = this;
        this.$body.empty();

        this.$body.append($('<div class="NB-feed-health-summary">').text(
            interpolate(
                gettext('%(total)s subscriptions · %(errors)s failing · %(stale)s quiet for 30+ days'),
                { total: response.total, errors: response.error_count, stale: response.stale_count },
                true
            )
        ));

        if (!response.broken.length) {
            this.$body.append($('<div class="NB-feed-health-empty">')
                .text(gettext('Every subscription is delivering.')));
            return;
        }

        _.each(response.broken, function (row) {
            var detail = [];
            if (row.errors_since_good) {
                detail.push(interpolate(
                    gettext('%(count)s failed fetches'), { count: row.errors_since_good }, true));
            }
            if (row.days_since_story !== null && row.days_since_story !== undefined) {
                detail.push(interpolate(
                    gettext('last story %(days)s days ago'), { days: row.days_since_story }, true));
            } else {
                detail.push(gettext('no story on record'));
            }

            var $row = $('<button type="button" class="NB-feed-health-row">')
                .attr('data-feed-id', row.feed_id)
                .append(
                    $('<span class="NB-feed-health-title">').text(row.feed_title),
                    $('<span class="NB-feed-health-detail">').text(detail.join(' · '))
                );
            self.$body.append($row);
        });
    }
});
