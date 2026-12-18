/* The app shell is shared by the briefs workspace and the persisted brief page.
   It deliberately knows nothing about the reader's models; the reader keeps its
   own rail controller for pane navigation. */
(function ($) {
    'use strict';

    var AppShell = {
        init: function () {
            if (!$('body').hasClass('NB-app-body')) return;
            this.$body = $('body');
            this.$panel = $('.NB-app-notifications-panel');
            this.$toggle = $('.NB-app-notifications-toggle');
            this.$dot = $('.NB-app-notification-dot');
            this.markActive();
            this.bind();
            this.loadNotifications();
            this.bindBriefs();
        },

        csrf: function () {
            var match = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
            return match ? decodeURIComponent(match[1]) : '';
        },

        post: function (name, payload) {
            var url = (window.NEWSBLUR && NEWSBLUR.URLs && NEWSBLUR.URLs[name]) || '';
            if (!url) return $.Deferred().reject().promise();
            return $.ajax({
                url: url, type: 'POST', dataType: 'json',
                contentType: 'application/json',
                data: JSON.stringify(payload || {}),
                headers: {'X-CSRFToken': this.csrf()}
            });
        },

        bindBriefs: function () {
            var self = this;
            $('.NB-app-tabs a[href^="#"]').on('click', function () {
                $('.NB-app-tabs a').removeClass('NB-active').removeAttr('aria-current');
                $(this).addClass('NB-active').attr('aria-current', 'location');
            });
            $('[data-brief-filter]').on('input', function () {
                var term = $(this).val().toLowerCase().trim();
                var shown = 0;
                $('[data-brief-row]').each(function () {
                    var match = !term || ($(this).data('search') || '').indexOf(term) !== -1;
                    $(this).toggle(match);
                    if (match) shown += 1;
                });
                $('[data-brief-no-results]').toggleClass('NB-hidden', shown !== 0);
            });
            $('[data-schedule-toggle]').on('click', function () {
                var $button = $(this);
                var active = $button.data('active') === 1 || $button.data('active') === '1';
                self.post('scheduled-digest-toggle', {id: $button.data('schedule-toggle'), action: active ? 'pause' : 'resume'})
                    .done(function () { window.location.reload(); })
                    .fail(function () { self.flash($button, gettext('Could not update the schedule.')); });
            });
            $('[data-schedule-edit]').on('click', function () {
                var id = parseInt($(this).attr('data-schedule-edit'), 10);
                if (window.NEWSBLUR && NEWSBLUR.Views && NEWSBLUR.Views.ScheduledDigestDialog) {
                    NEWSBLUR.Views.ScheduledDigestDialog.open({id: id});
                }
            });
            $('[data-schedule-run]').on('click', function () {
                var $button = $(this);
                $button.prop('disabled', true).text(gettext('Starting…'));
                self.post('scheduled-digest-run', {id: $button.data('schedule-run')})
                    .done(function (data) {
                        if (data && data.code === 1) window.location.reload();
                        else self.flash($button, (data && data.message) || gettext('Could not run the schedule.'));
                    })
                    .fail(function () { self.flash($button, gettext('Could not run the schedule.')); });
            });
            $('[data-schedule-delete]').on('click', function () {
                var $button = $(this);
                if (!window.confirm(gettext('Delete this scheduled brief? Its past results stay in history.'))) return;
                self.post('scheduled-digest-toggle', {id: $button.data('schedule-delete'), action: 'delete'})
                    .done(function () { window.location.reload(); })
                    .fail(function () { self.flash($button, gettext('Could not delete the schedule.')); });
            });
        },

        flash: function ($anchor, message) {
            var $note = $('<p class="NB-app-flash" role="status"></p>').text(message);
            $anchor.closest('article, section').append($note);
            window.setTimeout(function () { $note.remove(); }, 5000);
        },

        markActive: function () {
            var path = window.location.pathname;
            var section = null;
            var rootPath = path.replace(/reader\/?$/, '');
            if (rootPath === '/' || rootPath === '') {
                section = 'dashboard';
            } else if (path.indexOf('/saved/knowledge') === 0) {
                section = 'knowledge';
            } else if (path.indexOf('/saved') === 0) {
                section = 'saved';
            } else if (path === '/folder/everything') {
                section = 'all';
            } else if (path.indexOf('/search') === 0) {
                var params = new URLSearchParams(window.location.search);
                section = params.get('research') === 'history' ? 'research'
                    : (params.get('topics') === '1' ? 'topics' : 'search');
            } else if (path.indexOf('/briefs') !== -1 || path.indexOf('/ai/brief/') !== -1) {
                section = 'briefs';
            } else if (path.indexOf('/digest') !== -1) {
                section = 'digest';
            } else if (path.indexOf('/add') === 0) {
                section = 'add';
            }
            $('#NB-rail .NB-rail-item').removeClass('NB-active').removeAttr('aria-current');
            if (section) {
                $('#NB-rail .NB-rail-item[data-rail-action="' + section + '"]')
                    .addClass('NB-active').attr('aria-current', 'page');
            }
        },

        bind: function () {
            var self = this;
            this.$toggle.on('click', function (event) {
                event.preventDefault();
                self.togglePanel();
            });
            $('.NB-app-notifications-read').on('click', function () { self.markAllRead(); });
            $(document).on('keydown.app-shell', function (event) {
                if (event.key === 'Escape') self.closePanel(true);
            });
            $(document).on('click.app-shell', function (event) {
                if (!$(event.target).closest('.NB-schedule-menu').length) {
                    $('.NB-schedule-menu[open]').removeAttr('open');
                }
                if ($(event.target).closest('.NB-app-topbar').length) return;
                self.closePanel();
            });
            // Opening another workspace closes any open sheet/dialog before the
            // navigation paints, so the destination never inherits a stale layer.
            $('#NB-rail .NB-rail-item').on('click', function () {
                self.closePanel();
                $('.NB-sheet, .NB-modal').addClass('NB-closing');
            });
        },

        togglePanel: function () {
            var open = this.$panel.prop('hidden');
            if (open) {
                this.$panel.prop('hidden', false);
                this.$toggle.attr('aria-expanded', 'true');
                this.$panel.find('a, button').first().trigger('focus');
            } else {
                this.closePanel();
            }
        },

        closePanel: function (restore_focus) {
            if (this.$panel.prop('hidden')) return;
            this.$panel.prop('hidden', true);
            this.$toggle.attr('aria-expanded', 'false');
            if (restore_focus) this.$toggle.trigger('focus');
        },

        loadNotifications: function () {
            var self = this;
            var url = (window.NEWSBLUR && NEWSBLUR.URLs && NEWSBLUR.URLs['reader-notifications']) || '';
            if (!url) return;
            $.getJSON(url, {limit: 8}).done(function (data) {
                if (!data || data.code !== 0) return;
                var rows = data.notifications || [];
                self.$dot.prop('hidden', !data.unread);
                var $list = self.$panel.find('.NB-app-notifications-list').empty();
                if (!rows.length) {
                    $list.append($('<li class="NB-app-empty"></li>').text(gettext('Nothing yet.')));
                    return;
                }
                rows.forEach(function (row) {
                    var $li = $('<li class="NB-app-notification"></li>');
                    var $a = $('<a></a>').attr('href', row.url || '#').text(row.title || '');
                    if (!row.read) $a.addClass('NB-unread');
                    $li.append($a);
                    if (row.body) $li.append($('<div class="NB-app-notification-body"></div>').text(row.body.slice(0, 180)));
                    $list.append($li);
                });
            });
        },

        markAllRead: function () {
            var self = this;
            var url = (window.NEWSBLUR && NEWSBLUR.URLs && NEWSBLUR.URLs['reader-notifications']) || '';
            if (!url) return;
            $.ajax({
                url: url, type: 'POST', dataType: 'json',
                data: JSON.stringify({all: true}),
                contentType: 'application/json',
                headers: {'X-CSRFToken': self.csrf()}
            }).done(function () {
                self.$dot.prop('hidden', true);
                self.$panel.find('.NB-unread').removeClass('NB-unread');
            });
        }
    };

    $(function () { AppShell.init(); });
    window.NEWSBLUR = window.NEWSBLUR || {};
    NEWSBLUR.AppShell = AppShell;
})(jQuery);
