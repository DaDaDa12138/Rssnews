// reader_ai_settings.js: the AI endpoint, edited in the reader.
//
// The summary button only works when an endpoint is configured, and until now that
// meant editing .env and restarting the container. This window writes the same values
// to a database row instead: paste a base URL and a key, press Test, and the next
// summary uses it. The key is only ever shown masked, so an empty field means "keep
// the stored key" rather than "erase it".

NEWSBLUR.ReaderAISettings = function (options) {
    var defaults = {
        'onOpen': function () {
            $(window).trigger('resize.simplemodal');
        },
        'width': 620
    };

    this.options = $.extend({}, defaults, options);
    this.config = null;
    this.runner();
};

NEWSBLUR.ReaderAISettings.prototype = new NEWSBLUR.Modal;
NEWSBLUR.ReaderAISettings.prototype.constructor = NEWSBLUR.ReaderAISettings;

_.extend(NEWSBLUR.ReaderAISettings.prototype, {

    runner: function () {
        this.make_modal();
        this.open_modal();
        this.fetch();
    },

    field: function (name, label, options) {
        options = options || {};
        var $input = $.make('input', {
            type: options.type || 'text',
            className: 'NB-ai-settings-input NB-ai-settings-' + name,
            placeholder: options.placeholder || ''
        });
        if (options.value !== undefined) $input.val(options.value);
        return $.make('label', { className: 'NB-ai-settings-field' }, [
            $.make('span', { className: 'NB-ai-settings-label' }, label),
            $input
        ]);
    },

    make_modal: function () {
        var self = this;

        this.$enabled = $.make('input', { type: 'checkbox', className: 'NB-ai-settings-enabled' });

        this.$status = $.make('div', { className: 'NB-ai-settings-status' });
        this.$budget_hint = $.make('p', { className: 'NB-ai-settings-budget-hint' },
            gettext('Max tokens is the per-call output ceiling (up to 8000). Detailed analysis on reasoning models may need 6000–8000; daily and monthly budgets still apply.'));
        this.$result = $.make('div', { className: 'NB-ai-settings-result' });
        this.$usage = $.make('div', { className: 'NB-ai-settings-usage' });

        this.$save = $.make('button', { type: 'button', className: 'NB-modal-submit-button NB-ai-settings-save' }, gettext('Save'));
        this.$save.on('click', function (e) {
            e.preventDefault();
            self.save();
        });

        this.$test = $.make('button', { type: 'button', className: 'NB-modal-submit-button NB-ai-settings-test' }, gettext('Test connection'));
        this.$test.on('click', function (e) {
            e.preventDefault();
            self.test();
        });

        this.$clear = $.make('button', { type: 'button', className: 'NB-ai-settings-clear' }, gettext('Forget key'));
        this.$clear.on('click', function (e) {
            e.preventDefault();
            self.clear_key();
        });

        this.$modal = $.make('div', { className: 'NB-modal NB-modal-ai-settings' }, [
            $.make('h2', { className: 'NB-modal-title' }, [
                $.make('div', { className: 'NB-icon' }),
                gettext('AI summaries'),
                $.make('div', { className: 'NB-icon-dropdown' })
            ]),
            $.make('div', { className: 'NB-modal-subtitle' },
                gettext('Any OpenAI-compatible endpoint works. The key stays on the server and is only shown masked.')),
            $.make('div', { className: 'NB-ai-settings-form' }, [
                $.make('label', { className: 'NB-ai-settings-check' }, [this.$enabled, ' ', gettext('Enable AI summaries')]),
                this.field('base-url', gettext('Base URL'), { placeholder: 'https://api.openai.com/v1' }),
                this.field('api-key', gettext('API key'), { placeholder: gettext('leave empty to keep the stored key') }),
                this.field('model', gettext('Model'), { placeholder: 'gpt-4o-mini' }),
                $.make('div', { className: 'NB-ai-settings-advanced' }, [
                    this.field('timeout', gettext('Timeout (s)')),
                    this.field('max-tokens', gettext('Max tokens')),
                    this.field('max-chars', gettext('Input limit (chars)')),
                    this.field('budget-day', gettext('Daily token budget (0 = off)')),
                    this.field('budget-month', gettext('Monthly token budget (0 = off)')),
                    this.field('max-concurrent', gettext('Concurrent AI calls (0 = off)'))
                ])
            ]),
            this.$status,
            this.$budget_hint,
            this.$result,
            this.$usage,
            $.make('div', { className: 'NB-modal-submit' }, [this.$clear, this.$test, this.$save])
        ]);

        // field() built the inputs inside the form, so resolve them through the modal
        // element rather than through a view helper this class does not have.
        this.$base_url = this.$modal.find('.NB-ai-settings-base-url');
        this.$api_key = this.$modal.find('.NB-ai-settings-api-key');
        this.$model = this.$modal.find('.NB-ai-settings-model');
        this.$timeout = this.$modal.find('.NB-ai-settings-timeout');
        this.$max_tokens = this.$modal.find('.NB-ai-settings-max-tokens');
        this.$max_chars = this.$modal.find('.NB-ai-settings-max-chars');
        this.$budget_day = this.$modal.find('.NB-ai-settings-budget-day');
        this.$budget_month = this.$modal.find('.NB-ai-settings-budget-month');
        this.$max_concurrent = this.$modal.find('.NB-ai-settings-max-concurrent');
    },

    fetch: function () {
        var self = this;
        $.getJSON(NEWSBLUR.URLs['ai-config'], function (response) {
            if (!response || response.code !== 1) {
                self.set_status((response && response.message) || gettext('Could not read the AI settings.'), true);
                return;
            }
            self.config = response.config;
            self.render();
            self.load_usage();
        }).fail(function () {
            self.set_status(gettext('Could not read the AI settings.'), true);
        });
    },

    render: function () {
        var config = this.config || {};
        this.$modal.find('.NB-ai-settings-enabled').prop('checked', !!config.enabled);
        this.$base_url.val(config.base_url || '');
        this.$model.val(config.model || '');
        this.$timeout.val(config.timeout || 60);
        this.$max_tokens.val(config.max_tokens || 400);
        this.$max_chars.val(config.max_input_chars || 6000);
        this.$budget_day.val(config.daily_token_budget || 0);
        this.$budget_month.val(config.monthly_token_budget || 0);
        this.$max_concurrent.val(config.max_concurrent || 0);
        this.$api_key.val('').attr('placeholder', config.api_key_set
            ? interpolate(gettext('saved: %(mask)s — leave empty to keep it'), { mask: config.api_key }, true)
            : gettext('paste the API key'));

        if (config.source === 'environment') {
            this.set_status(gettext('Currently read from the environment. Saving here overrides it.'), false);
        } else if (config.usable) {
            this.set_status(interpolate(gettext('Using %(model)s at %(url)s'), {
                model: config.model, url: config.base_url
            }, true), false);
        } else {
            this.set_status(gettext('No endpoint configured yet — summaries are off.'), false);
        }
    },

    payload: function () {
        return {
            enabled: this.$modal.find('.NB-ai-settings-enabled').is(':checked'),
            base_url: this.$base_url.val().trim(),
            api_key: this.$api_key.val().trim(),
            model: this.$model.val().trim(),
            timeout: parseInt(this.$timeout.val(), 10),
            max_tokens: parseInt(this.$max_tokens.val(), 10),
            max_input_chars: parseInt(this.$max_chars.val(), 10),
            daily_token_budget: parseInt(this.$budget_day.val(), 10) || 0,
            monthly_token_budget: parseInt(this.$budget_month.val(), 10) || 0,
            max_concurrent: parseInt(this.$max_concurrent.val(), 10) || 0
        };
    },

    save: function () {
        var self = this;
        this.busy(true);
        $.ajax({
            url: NEWSBLUR.URLs['ai-config'],
            type: 'POST',
            contentType: 'application/json',
            data: JSON.stringify(this.payload()),
            success: function (response) {
                self.busy(false);
                if (!response || response.code !== 1) {
                    self.set_status((response && response.message) || gettext('Could not save.'), true);
                    return;
                }
                self.config = response.config;
                self.render();
                self.load_usage();
                self.set_status(gettext('Saved. The next summary uses this endpoint.'), false);
            },
            error: function () {
                self.busy(false);
                self.set_status(gettext('Could not save.'), true);
            }
        });
    },

    test: function () {
        var self = this;
        this.busy(true);
        this.$result.removeClass('NB-ai-settings-result-error').text(gettext('Asking the endpoint…'));
        $.ajax({
            url: NEWSBLUR.URLs['ai-test'],
            type: 'POST',
            contentType: 'application/json',
            data: '{}',
            success: function (response) {
                self.busy(false);
                if (!response || response.code !== 1) {
                    self.$result.addClass('NB-ai-settings-result-error')
                        .text((response && response.message) || gettext('The endpoint did not answer.'));
                    return;
                }
                self.$result.removeClass('NB-ai-settings-result-error').text(
                    interpolate(gettext('%(model)s answered in %(ms)s ms: %(sample)s'), {
                        model: response.model, ms: response.elapsed_ms, sample: response.sample
                    }, true));
            },
            error: function () {
                self.busy(false);
                self.$result.addClass('NB-ai-settings-result-error').text(gettext('The endpoint did not answer.'));
            }
        });
    },

    clear_key: function () {
        var self = this;
        $.ajax({
            url: NEWSBLUR.URLs['ai-config'],
            type: 'POST',
            contentType: 'application/json',
            data: JSON.stringify(_.extend(this.payload(), { api_key: '', clear_api_key: true })),
            success: function (response) {
                if (response && response.code === 1) {
                    self.config = response.config;
                    self.render();
                    self.set_status(gettext('The stored key was removed.'), false);
                }
            }
        });
    },

    load_usage: function () {
        var self = this;
        $.getJSON(NEWSBLUR.URLs['ai-usage'], { days: 14 }, function (response) {
            if (!response || response.code !== 1) return;
            self.render_usage(response);
        });
    },

    render_usage: function (data) {
        var self = this;
        this.$usage.empty();
        if (data.budget) {
            var b = data.budget;
            var day = b.day_limit ? interpolate(gettext('%(used)s / %(limit)s today'), {
                used: self.thousands(b.day || 0), limit: self.thousands(b.day_limit)
            }, true) : interpolate(gettext('%(used)s today · no daily limit'), {
                used: self.thousands(b.day || 0)
            }, true);
            var month = b.month_limit ? interpolate(gettext('%(used)s / %(limit)s this month'), {
                used: self.thousands(b.month || 0), limit: self.thousands(b.month_limit)
            }, true) : interpolate(gettext('%(used)s this month · no monthly limit'), {
                used: self.thousands(b.month || 0)
            }, true);
            var $budget = $.make('div', { className: 'NB-ai-settings-budget' }, [
                $.make('div', { className: 'NB-ai-settings-usage-title' }, gettext('Token budget')),
                $.make('div', { className: 'NB-ai-settings-budget-line' }, day),
                $.make('div', { className: 'NB-ai-settings-budget-line' }, month),
                (b.auto_day_limit || b.auto_month_limit) ? $.make('div', { className: 'NB-ai-settings-budget-line' },
                    interpolate(gettext('Scheduled briefs: %(used)s / %(limit)s today'), {
                        used: self.thousands(b.auto_day || 0), limit: self.thousands(b.auto_day_limit || 0)
                    }, true)) : null,
                $.make('div', { className: 'NB-ai-settings-budget-line' },
                    b.max_concurrent ? interpolate(gettext('%(live)s of %(limit)s AI calls in flight'), {
                        live: b.concurrent || 0, limit: b.max_concurrent
                    }, true) : gettext('No concurrency limit configured.')),
                b.unknown ? $.make('div', { className: 'NB-ai-settings-budget-unknown' },
                    interpolate(gettext('%(tokens)s tokens were sent with unknown billing (timeouts or disconnects).'), {
                        tokens: self.thousands(b.unknown)
                    }, true)) : null
            ]);
            this.$usage.append($budget);
        }
        if (!data.daily || !data.daily.length) {
            this.$usage.append($.make('div', { className: 'NB-ai-settings-usage-empty' },
                gettext('No calls in the last two weeks.')));
            return;
        }

        var $table = $.make('table', { className: 'NB-ai-settings-usage-table' });
        $table.append($.make('tr', {}, [
            $.make('th', {}, gettext('Day')),
            $.make('th', {}, gettext('Length')),
            $.make('th', {}, gettext('Calls')),
            $.make('th', {}, gettext('Tokens'))
        ]));

        _.each(data.daily, function (row) {
            $table.append($.make('tr', {}, [
                $.make('td', {}, row.day),
                $.make('td', {}, self.style_label(row.style)),
                $.make('td', { className: 'NB-ai-settings-num' },
                    row.errors ? row.calls + ' (' + row.errors + '✕)' : String(row.calls)),
                $.make('td', { className: 'NB-ai-settings-num' }, self.thousands(row.tokens))
            ]));
        });

        this.$usage.append($.make('div', { className: 'NB-ai-settings-usage-title' },
            interpolate(gettext('Last %(days)s days: %(calls)s calls, %(tokens)s tokens'), {
                days: data.days, calls: data.totals.calls, tokens: self.thousands(data.totals.tokens)
            }, true)));
        this.$usage.append($table);
    },

    style_label: function (style) {
        var labels = {
            short: gettext('One line'),
            brief: pgettext('summary length', 'Brief'),
            detailed: pgettext('summary length', 'Detailed'),
            digest: gettext('Briefing')
        };
        return labels[style] || style;
    },

    thousands: function (value) {
        return String(value === undefined || value === null ? 0 : value)
            .replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    },

    set_status: function (message, is_error) {
        this.$status.text(message).toggleClass('NB-ai-settings-status-error', !!is_error);
    },

    busy: function (on) {
        this.$save.prop('disabled', !!on);
        this.$test.prop('disabled', !!on);
        this.$modal.toggleClass('NB-ai-settings-busy', !!on);
    }
});

// The preferences window is a simplemodal dialog and something inside it calls
// stopPropagation() on bubble, so a delegated jQuery handler on document never
// runs. Capture phase does run -- register once here, at script load.
document.addEventListener('click', function (e) {
    var target = e.target;
    var trigger = target && target.closest ? target.closest('.NB-preference-ai-open') : null;
    if (!trigger) return;
    e.preventDefault();
    if (window.$ && $.modal) {
        $.modal.close();
    }
    // simplemodal tears its container down on the next animation frame; opening the
    // next dialog in the same tick gets swallowed by that teardown. Wait it out.
    setTimeout(function () {
        if (NEWSBLUR.reader && NEWSBLUR.reader.open_ai_settings) {
            NEWSBLUR.reader.open_ai_settings();
        }
    }, 300);
}, true);
