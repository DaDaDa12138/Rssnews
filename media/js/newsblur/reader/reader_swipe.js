// reader_swipe.js: horizontal swipes move between stories on touch devices.
//
// Vertical scrolling and the pull-to-refresh gesture own the same pane, so a
// swipe is only claimed once the finger has travelled further sideways than up
// or down. A swipe left goes to the next story, a swipe right to the previous
// one, matching the direction the story list reads in.

NEWSBLUR.reader_swipe = {

    MIN_DISTANCE: 56,
    MAX_TIME: 700,

    attach: function (reader) {
        var pane = document.getElementById('story_titles');
        if (!pane || !window.addEventListener) return;

        this.reader = reader;
        this.pane = pane;
        this.start = null;

        pane.addEventListener('touchstart', _.bind(this.handle_start, this), { passive: true });
        pane.addEventListener('touchmove', _.bind(this.handle_move, this), { passive: true });
        pane.addEventListener('touchend', _.bind(this.handle_end, this), { passive: true });
        pane.addEventListener('touchcancel', _.bind(this.handle_cancel, this), { passive: true });
    },

    handle_start: function (e) {
        this.start = null;
        if (e.touches.length !== 1) return;
        if (!this.is_narrow()) return;
        // A modal on screen owns the gesture.
        if ($('.NB-modal:visible').length) return;

        var touch = e.touches[0];
        this.start = {
            x: touch.clientX,
            y: touch.clientY,
            at: Date.now(),
            claimed: false
        };
    },

    handle_move: function (e) {
        if (!this.start || e.touches.length !== 1) return;
        var touch = e.touches[0];
        var dx = touch.clientX - this.start.x;
        var dy = touch.clientY - this.start.y;

        if (!this.start.claimed) {
            if (Math.abs(dx) < 12 && Math.abs(dy) < 12) return;
            // Vertical travel wins: let the list scroll.
            if (Math.abs(dy) >= Math.abs(dx)) {
                this.start = null;
                return;
            }
            this.start.claimed = true;
        }
    },

    handle_end: function (e) {
        var start = this.start;
        this.start = null;
        if (!start || !start.claimed) return;

        var touch = e.changedTouches && e.changedTouches[0];
        if (!touch) return;
        if (Date.now() - start.at > this.MAX_TIME) return;

        var dx = touch.clientX - start.x;
        if (Math.abs(dx) < this.MIN_DISTANCE) return;

        if (dx < 0) {
            this.reader.show_next_story(1);
        } else {
            this.reader.show_previous_story();
        }
    },

    handle_cancel: function () {
        this.start = null;
    },

    is_narrow: function () {
        return $(window).width() <= 768;
    }
};
