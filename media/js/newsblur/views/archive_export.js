/* Shared archive preview/export dialog for saved stories, research answers and briefs. */
(function ($) {
    'use strict';

    var Archive = {
        current: null,
        preview: null,

        open: function (options) {
            if ($('.NB-archive-dialog').length) return;
            var opts = options || {};
            this.current = opts;
            this.preview = null;
            var title = opts.title || gettext('Export archive');
            var html = '' +
                '<div class="NB-archive-dialog">' +
                '  <h2 class="NB-archive-title">' + _.escape(title) + '</h2>' +
                '  <p class="NB-archive-intro">' + _.escape(gettext('Preview what will be included before downloading. Exports are generated on the server without AI calls.')) + '</p>' +
                '  <div class="NB-archive-options">' +
                '    <label class="NB-archive-option NB-archive-excerpt"><input type="checkbox" class="NB-archive-include-excerpt"> ' + _.escape(gettext('Include a short public excerpt from each article')) + '</label>' +
                '    <label class="NB-archive-option NB-archive-private"><input type="checkbox" class="NB-archive-include-private"> ' + _.escape(gettext('Include my private notes, highlights and personal tags')) + '</label>' +
                '    <p class="NB-archive-warning">' + _.escape(gettext('Private material is off by default. It may contain sensitive information; include it only if you intend to share this file.')) + '</p>' +
                '  </div>' +
                '  <div class="NB-archive-actions">' +
                '    <button type="button" class="NB-button NB-button-primary NB-archive-preview-button">' + _.escape(gettext('Preview')) + '</button>' +
                '    <button type="button" class="NB-button NB-archive-download" disabled>' + _.escape(gettext('Download')) + '</button>' +
                '    <button type="button" class="NB-button NB-button-quiet NB-archive-close">' + _.escape(gettext('Close')) + '</button>' +
                '  </div>' +
                '  <div class="NB-archive-status" role="status" aria-live="polite"></div>' +
                '  <div class="NB-archive-preview" tabindex="-1"></div>' +
                '</div>';
            $.modal(html, {
                minWidth: 520, maxWidth: 620, overlayClose: true,
                onOpen: function (dialog) {
                    dialog.container.addClass('NB-modal');
                    $(dialog.overlay[0]).show();
                    $(dialog.container[0]).show();
                    $(dialog.data[0]).show();
                    _.defer(function () { $.modal.resize(); });
                }
            });
            var self = this;
            var $dialog = $('.NB-archive-dialog');
            if (opts.kind === 'digest') {
                $dialog.find('.NB-archive-excerpt').prop('hidden', true);
                var $private = $dialog.find('.NB-archive-private');
                $private.contents().filter(function () { return this.nodeType === 3; }).remove();
                $private.append(document.createTextNode(gettext('Include the answer text and any private notes')));
            }
            $dialog.on('click', '.NB-archive-close', function () { $.modal.close(); });
            $dialog.on('click', '.NB-archive-preview-button', function () {
                self.runPreview($dialog);
            });
            $dialog.on('click', '.NB-archive-download', function () {
                self.download($dialog);
            });
            $dialog.on('change', '.NB-archive-include-private, .NB-archive-include-excerpt', function () {
                self.preview = null;
                $dialog.find('.NB-archive-download').prop('disabled', true);
                $dialog.find('.NB-archive-preview').empty();
                $dialog.find('.NB-archive-status').removeClass('NB-error').text(
                    gettext('Options changed. Preview again before downloading.')
                );
            });
            _.defer(function () {
                $dialog.find('.NB-archive-preview').trigger('focus');
                $.modal.resize();
            });
        },

        params: function ($dialog, for_preview) {
            var opts = this.current || {};
            var params = {
                kind: opts.kind || 'articles',
                include_private: $dialog.find('.NB-archive-include-private').is(':checked') ? '1' : '0',
                include_excerpt: $dialog.find('.NB-archive-include-excerpt').is(':checked') ? '1' : '0'
            };
            if (params.kind === 'digest') {
                params.digest_id = opts.digest_id;
            } else if (opts.hashes && opts.hashes.length) {
                params.hashes = opts.hashes.join(',');
            } else {
                if (opts.range) params.range = opts.range;
                if (opts.q) params.q = opts.q;
                if (opts.tag) params.tag = opts.tag;
                if (opts.scope) params.scope = opts.scope;
                if (opts.source) params.source = opts.source;
            }
            return params;
        },

        runPreview: function ($dialog) {
            var self = this;
            var $button = $dialog.find('.NB-archive-preview-button').prop('disabled', true);
            var $status = $dialog.find('.NB-archive-status').removeClass('NB-error').text(gettext('Preparing preview…'));
            $dialog.find('.NB-archive-download').prop('disabled', true);
            this.preview = null;
            var params = this.params($dialog, true);
            var query = [];
            _.each(params, function (value, key) {
                if (value !== undefined && value !== null && value !== '') {
                    query.push(encodeURIComponent(key) + '=' + encodeURIComponent(value));
                }
            });
            var url = NEWSBLUR.URLs['archive-preview'] + (NEWSBLUR.URLs['archive-preview'].indexOf('?') === -1 ? '?' : '&') + query.join('&');
            fetch(url, {
                credentials: 'same-origin',
                headers: {'Accept': 'application/json', 'X-Requested-With': 'XMLHttpRequest'}
            }).then(function (response) {
                if (!response.ok) throw new Error('HTTP ' + response.status);
                return response.json();
            }).then(function (data) {
                $button.prop('disabled', false);
                if (!data || data.code !== 1) {
                    $status.addClass('NB-error').text((data && data.message) || gettext('Could not prepare this export.'));
                    return;
                }
                self.preview = data;
                self.paintPreview($dialog, data);
                $status.text(gettext('Preview ready. Review it before downloading.'));
                $dialog.find('.NB-archive-download').prop('disabled', false);
                _.defer(function () {
                    $dialog.find('.NB-archive-download').trigger('focus');
                    $.modal.resize();
                });
            }).catch(function () {
                $button.prop('disabled', false);
                $status.addClass('NB-error').text(gettext('Could not prepare this export.'));
            });
        },

        paintPreview: function ($dialog, data) {
            var $preview = $dialog.find('.NB-archive-preview').empty();
            var $summary = $('<div class="NB-archive-summary"></div>');
            $summary.append($('<p class="NB-archive-count"></p>').text(
                interpolate(gettext('%(count)s item(s) will be included'), { count: data.count || 0 }, true)
            ));
            if (data.total_available && data.total_available > (data.count || 0)) {
                $summary.append($('<p class="NB-archive-meta"></p>').text(
                    interpolate(gettext('%(total)s matching items were available; this export is bounded.'), {
                        total: data.total_available
                    }, true)
                ));
            }
            if (data.fields && data.fields.length) {
                $summary.append($('<p class="NB-archive-meta"></p>').text(
                    gettext('Fields: ') + data.fields.join(', ')
                ));
            }
            if (data.scope_note) {
                $summary.append($('<p class="NB-archive-meta"></p>').text(data.scope_note));
            }
            if (data.requires_private && !$dialog.find('.NB-archive-include-private').is(':checked')) {
                $summary.append($('<p class="NB-archive-warning"></p>').text(
                    gettext('This answer may contain private material. The answer text is omitted unless you include private material.')
                ));
            }
            if (data.omissions && data.omissions.length) {
                var $omissions = $('<ul class="NB-archive-omissions"></ul>');
                _.each(data.omissions, function (item) {
                    $omissions.append($('<li></li>').text(item));
                });
                $summary.append($('<p class="NB-archive-meta"></p>').text(gettext('Omitted:')), $omissions);
            }
            $preview.append($summary);
            var items = data.items || data.records || [];
            if (items.length) {
                var $list = $('<ul class="NB-archive-items"></ul>');
                _.each(items.slice(0, 12), function (item) {
                    $list.append($('<li></li>').text(item.title || item.id || gettext('Untitled')));
                });
                if (items.length > 12) {
                    $list.append($('<li class="NB-archive-meta"></li>').text(
                        interpolate(gettext('… and %(count)s more'), { count: items.length - 12 }, true)
                    ));
                }
                $preview.append($list);
            }
            $preview.append($('<p class="NB-archive-meta"></p>').text(
                gettext('The server checks your account again when the download starts. Nothing is fetched from arbitrary URLs.')
            ));
        },

        filename: function (header) {
            var match = /filename\*=UTF-8''([^;]+)/i.exec(header || '');
            if (match) {
                try { return decodeURIComponent(match[1]); } catch (ignored) {}
            }
            match = /filename="?([^";]+)"?/i.exec(header || '');
            return match ? match[1] : 'newsblur-export';
        },

        download: function ($dialog) {
            if (!this.preview || !this.preview.snapshot) return;
            var self = this;
            var $button = $dialog.find('.NB-archive-download').prop('disabled', true);
            var $status = $dialog.find('.NB-archive-status').removeClass('NB-error').text(gettext('Building your download…'));
            var xhr = new XMLHttpRequest();
            xhr.open('POST', NEWSBLUR.URLs['archive-export']);
            xhr.setRequestHeader('Content-Type', 'application/json');
            xhr.setRequestHeader('X-CSRFToken', NEWSBLUR.csrf_token());
            xhr.responseType = 'blob';
            xhr.onload = function () {
                $button.prop('disabled', false);
                if (xhr.status >= 200 && xhr.status < 300) {
                    var blob = xhr.response;
                    var url = URL.createObjectURL(blob);
                    var link = document.createElement('a');
                    link.href = url;
                    link.download = self.filename(xhr.getResponseHeader('Content-Disposition'));
                    document.body.appendChild(link);
                    link.click();
                    document.body.removeChild(link);
                    setTimeout(function () { URL.revokeObjectURL(url); }, 5000);
                    $status.text(gettext('Download started.'));
                } else {
                    var message = gettext('Could not build this export.');
                    try {
                        blob = xhr.response;
                        blob.text().then(function (text) {
                            try {
                                var parsed = JSON.parse(text);
                                if (parsed && parsed.message) message = parsed.message;
                            } catch (ignored) {}
                            $status.addClass('NB-error').text(message);
                        });
                    } catch (ignored) {
                        $status.addClass('NB-error').text(message);
                    }
                }
            };
            xhr.onerror = function () {
                $button.prop('disabled', false);
                $status.addClass('NB-error').text(gettext('Could not build this export.'));
            };
            xhr.send(JSON.stringify({ snapshot: this.preview.snapshot }));
        }
    };

    NEWSBLUR.ArchiveExport = Archive;
})(jQuery);
