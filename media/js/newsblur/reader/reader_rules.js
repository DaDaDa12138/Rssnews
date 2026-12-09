// reader_rules.js: the rules window — standing instructions over incoming stories.
//
// A rule is "when <field> <operator> <value>, then <action>". The list is small by
// nature, so everything fits in one window: the rules that exist, a form to add
// one, and a switch to pause a rule without deleting it.

NEWSBLUR.ReaderRules = function (options) {
    var defaults = {
        'onOpen': function () {
            $(window).trigger('resize.simplemodal');
        },
        'width': 640
    };

    this.options = $.extend({}, defaults, options);
    this.rules = [];
    this.runner();
};

NEWSBLUR.ReaderRules.prototype = new NEWSBLUR.Modal;
NEWSBLUR.ReaderRules.prototype.constructor = NEWSBLUR.ReaderRules;

_.extend(NEWSBLUR.ReaderRules.prototype, {

    FIELD_LABELS: {
        title: gettext('Title'),
        author: gettext('Author'),
        url: gettext('URL'),
        content: gettext('Content')
    },

    OPERATOR_LABELS: {
        contains: gettext('contains'),
        startswith: gettext('starts with'),
        equals: gettext('is exactly'),
        regex: gettext('matches regex')
    },

    ACTION_LABELS: {
        mark_read: gettext('mark as read'),
        tag: gettext('add tag'),
        hide: gettext('hide')
    },

    runner: function () {
        this.make_modal();
        this.open_modal();
        this.fetch();
    },

    make_modal: function () {
        var self = this;

        this.$list = $.make('div', { className: 'NB-rules-list' });
        this.$form_error = $.make('div', { className: 'NB-rules-error' });

        this.$field = this.select('field', this.FIELD_LABELS);
        this.$operator = this.select('operator', this.OPERATOR_LABELS);
        this.$action = this.select('action', this.ACTION_LABELS);

        this.$value = $.make('input', {
            type: 'text', className: 'NB-rules-input NB-rules-value',
            placeholder: gettext('words to match')
        });
        this.$action_value = $.make('input', {
            type: 'text', className: 'NB-rules-input NB-rules-action-value',
            placeholder: gettext('tag name')
        }).hide();

        this.$feed = $.make('select', { className: 'NB-rules-input NB-rules-feed' });
        this.$feed.append($.make('option', { value: '' }, gettext('Every site')));
        // A flat list is enough for the picker: folders only group the same feeds.
        NEWSBLUR.assets.feeds.each(function (feed) {
            self.$feed.append($.make('option', { value: feed.id }, feed.get('feed_title')));
        });

        this.$action.on('change', function () {
            if ($(this).val() === 'tag') {
                self.$action_value.show();
            } else {
                self.$action_value.hide();
            }
        });

        this.$add = $.make('button', { type: 'button', className: 'NB-modal-submit-button NB-rules-add' }, gettext('Add rule'));
        this.$add.on('click', function (e) {
            e.preventDefault();
            self.save();
        });

        this.$modal = $.make('div', { className: 'NB-modal NB-modal-rules' }, [
            $.make('h2', { className: 'NB-modal-title' }, [
                $.make('div', { className: 'NB-icon' }),
                gettext('Rules'),
                $.make('div', { className: 'NB-icon-dropdown' })
            ]),
            $.make('div', { className: 'NB-modal-subtitle' },
                gettext('Rules run every 15 minutes over stories from the last two days.')),
            this.$list,
            $.make('div', { className: 'NB-rules-form' }, [
                $.make('div', { className: 'NB-rules-row' }, [
                    $.make('span', { className: 'NB-rules-when' }, gettext('When')),
                    this.$field, this.$operator, this.$value
                ]),
                $.make('div', { className: 'NB-rules-row' }, [
                    $.make('span', { className: 'NB-rules-when' }, gettext('in')),
                    this.$feed, $.make('span', { className: 'NB-rules-when' }, gettext('then')),
                    this.$action, this.$action_value
                ]),
                this.$form_error
            ]),
            $.make('div', { className: 'NB-modal-submit' }, [this.$add])
        ]);
    },

    select: function (name, labels) {
        var $select = $.make('select', { className: 'NB-rules-input NB-rules-' + name });
        _.each(labels, function (label, value) {
            $select.append($.make('option', { value: value }, label));
        });
        return $select;
    },

    fetch: function () {
        var self = this;
        $.getJSON(NEWSBLUR.URLs['rules'], function (response) {
            if (response && response.code === 1) {
                self.rules = response.rules;
                self.render();
            }
        });
    },

    render: function () {
        var self = this;
        this.$list.empty();

        if (!this.rules.length) {
            this.$list.append($.make('div', { className: 'NB-rules-empty' },
                gettext('No rules yet. Rules apply to new stories as they arrive.')));
            return;
        }

        _.each(this.rules, function (rule) {
            var summary = interpolate(
                gettext('When %(field)s %(operator)s “%(value)s” → %(action)s'),
                {
                    field: self.FIELD_LABELS[rule.field] || rule.field,
                    operator: self.OPERATOR_LABELS[rule.operator] || rule.operator,
                    value: rule.value,
                    action: self.ACTION_LABELS[rule.action] || rule.action
                }, true);

            var $row = $.make('div', { className: 'NB-rules-item' + (rule.active ? '' : ' NB-rules-paused') }, [
                $.make('div', { className: 'NB-rules-summary' }, summary),
                $.make('div', { className: 'NB-rules-actions' })
            ]);

            var $toggle = $.make('button', { type: 'button', className: 'NB-rules-toggle' },
                rule.active ? gettext('Pause') : gettext('Resume'));
            $toggle.on('click', function () {
                self.save({ id: rule.id, field: rule.field, operator: rule.operator, value: rule.value,
                            action: rule.action, action_value: rule.action_value, feed_id: rule.feed_id,
                            active: !rule.active });
            });

            var $delete = $.make('button', { type: 'button', className: 'NB-rules-delete' }, gettext('Delete'));
            $delete.on('click', function () {
                $.ajax({
                    url: NEWSBLUR.URLs['rules-delete'],
                    type: 'POST',
                    contentType: 'application/json',
                    data: JSON.stringify({ id: rule.id }),
                    success: function () { self.fetch(); }
                });
            });

            $row.find('.NB-rules-actions').append($toggle, $delete);
            self.$list.append($row);
        });
    },

    save: function (payload) {
        var self = this;
        var body = payload || {
            field: this.$field.val(),
            operator: this.$operator.val(),
            value: this.$value.val(),
            action: this.$action.val(),
            action_value: this.$action_value.val(),
            feed_id: this.$feed.val()
        };

        $.ajax({
            url: NEWSBLUR.URLs['rules'],
            type: 'POST',
            contentType: 'application/json',
            data: JSON.stringify(body),
            success: function (response) {
                if (response && response.code === 1) {
                    self.$form_error.text('');
                    if (!payload) {
                        self.$value.val('');
                        self.$action_value.val('');
                    }
                    self.fetch();
                } else {
                    self.$form_error.text((response && response.message) || gettext('Could not save the rule.'));
                }
            },
            error: function (xhr) {
                var message = gettext('Could not save the rule.');
                try {
                    message = JSON.parse(xhr.responseText).message || message;
                } catch (e) {}
                self.$form_error.text(message);
            }
        });
    }
});
