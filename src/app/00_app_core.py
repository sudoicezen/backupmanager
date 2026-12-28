class BackupManagerApp(App):

    TITLE = "Backup Manager"
    COMMANDS = (App.COMMANDS | {BMCommands}) if Provider is not None else App.COMMANDS
    SUB_TITLE = f"v{APP_VERSION} · rclone · restic · borg · kopia · snapshots"
    CSS = """
    /* Textual's default "tall" borders are drawn with partial-block characters that many terminal
       fonts render a little too wide/narrow, so boxes looked notched (sticking out on the left,
       cut in on the right). Plain rounded line borders render evenly everywhere. */
    Input, TextArea {
        border: round $primary 60%;
    }
    Input:focus, TextArea:focus {
        border: round $accent;
    }
    Input.-invalid {
        border: round $error 60%;
    }
    Input.-invalid:focus {
        border: round $error;
    }
    SelectCurrent {
        border: round $primary 60%;
    }
    Select:focus > SelectCurrent {
        border: round $accent;
    }
    SelectOverlay {
        border: round $accent;
    }
    ModalScreen {
        align: center middle;
    }
    Button {
        border: round $primary 45%;
        padding: 0 0;
    }
    Button:hover {
        border: round $accent;
    }
    Button:focus {
        border: round $accent;
        text-style: bold;
    }
    Button.-primary, Button.-success, Button.-warning, Button.-error {
        border: round $panel-lighten-3;
    }
    Button.-primary:focus, Button.-success:focus, Button.-warning:focus, Button.-error:focus,
    Button.-primary:hover, Button.-success:hover, Button.-warning:hover, Button.-error:hover {
        border: round $accent;
    }
    ActionMenuModal {
        align: left top;
        background: $background 20%;
    }
    ActionMenuModal.-centred {
        align: center middle;
    }
    #act-menu-box {
        height: auto;
        max-height: 80%;
        border: round $accent;
        background: $panel;
    }
    .act-heading {
        width: 100%;
        padding: 0 1;
        color: $accent;
        text-style: bold;
    }
    .act-heading.act-gap {
        margin-top: 1;
    }
    App.-win95 #act-menu-box {
        background: #c0c0c0;
        border: outer #ffffff;
    }
    NavMenuModal {
        align: left top;
        background: $background 40%;
    }
    #nav-menu-box {
        margin: 3 0 0 1;
        height: auto;
        max-height: 90%;
        border: round $accent;
        background: $panel;
    }
    .nav-level {
        width: 100%;
        height: auto;
    }
    .nav-level.hidden {
        display: none;
    }
    .nav-group {
        width: 100%;
        padding: 0 1;
        margin-top: 1;
        color: $text-muted;
    }
    .nav-title {
        width: 100%;
        padding: 0 1;
        margin-bottom: 1;
        text-style: bold underline;
        color: $accent;
    }
    .nav-back {
        width: 100%;
        min-width: 10;
        height: 1;
        border: none;
        background: $panel;
        content-align: left middle;
        text-align: left;
        text-style: italic;
        padding: 0 1;
        margin-bottom: 1;
    }
    .nav-back:hover, .nav-back:focus {
        background: $accent;
        color: auto 90%;
        text-style: bold;
        tint: transparent;
        border: none;
    }
    .nav-cat, .nav-tool {
        width: 100%;
        min-width: 10;
        height: 1;
        border: none;
        background: $panel;
        content-align: left middle;
        text-align: left;   /* Button centres its label by default; menus read better left-aligned */
        text-style: none;
        padding: 0 1;
    }
    .nav-cat {
        text-style: bold;
    }
    /* The highlighted entry: a solid bar with text in a contrasting colour (picked automatically for the
       theme). Button's own hover/focus effects (reverse video, tint) are switched off here, because they
       turned the label into an unreadable coloured block in some themes. */
    #act-menu-box .nav-tool {      /* (a long entry goes on in the next line: its end was cut off) */
        height: auto;
        min-height: 1;
    }
    .nav-cat:hover, .nav-tool:hover, .nav-cat:focus, .nav-tool:focus {
        background: $accent;
        color: auto 90%;
        text-style: bold;
        tint: transparent;
        border: none;
    }
    #modal-box {
        width: 90;
        max-width: 96%;
        height: auto;
        max-height: 90%;
        overflow-y: auto;
        border: thick $accent;
        background: $surface;
        padding: 1 2;
    }
    #remote-usage {
        height: 14;
    }
    #bp-bar {
        margin: 1 0;
        width: 100%;
    }
    #bp-tail {
        height: 16;
    }
    #lost-markers-list {
        height: auto;
        max-height: 26;
    }
    #jobcheck-list {
        height: auto;
        max-height: 20;
    }
    /* a small terminal (80x24): the list scrolls, so its title, hint and buttons always fit */
    JobChecklistModal #jobcheck-list {
        max-height: 35vh;
    }
    #snap-box {
        width: 96%;
        height: 92%;
        border: thick $accent;
        background: $panel;
        padding: 0 1;
    }
    #snap-panes {
        height: 1fr;
    }
    #snap-left {
        width: 45%;
        height: 100%;
    }
    #snap-right {
        width: 1fr;
        height: 100%;
        padding-left: 1;
    }
    #snap-list, #snap-files {
        height: 1fr;
    }
    #snap-status {
        height: auto;
        padding: 0 1;
    }
    #modal-box-wide {
        width: 120;
        max-width: 96%;
        height: auto;
        max-height: 92%;
        overflow-y: auto;
        border: thick $accent;
        background: $surface;
        padding: 1 2;
    }
    /* Labels size to their content by default, so long lines (install commands, paths,
       hints) were clipped at the modal edge. Make them fill the box so the text wraps. */
    #modal-box Label, #modal-box-wide Label {
        width: 100%;
    }
    /* Checkbox labels are one line sized to their text, so long ones were cut off at the
       dialog edge. Full width + auto height lets them wrap. */
    #modal-box Checkbox, #modal-box-wide Checkbox {
        width: 100%;
        height: auto;
    }
    .modal-buttons Button {
        width: auto;
    }
    #dep-cmd {
        height: 5;
        border: solid $warning;
        background: $surface-darken-1;
    }
    .form-row {
        height: auto;
        width: 100%;
    }
    .form-col {
        width: 1fr;
        height: auto;
        margin-right: 1;
    }
    .modal-title {
        text-style: bold;
        color: $accent;
        margin-bottom: 1;
    }
    .modal-buttons {
        margin-top: 1;
        height: auto;
        align: right middle;
    }
    .modal-buttons Button {
        margin-left: 1;
    }
    Screen.-narrow #btn-theme, Screen.-narrow #btn-about, Screen.-narrow #btn-fav-toggle {
        display: none;
    }
    #top-nav-bar {
        height: auto;
        background: $panel;
        border-bottom: solid $primary;
        padding: 0 1;
        align: left middle;
    }
    #nav-menu {
        min-width: 14;
        margin-right: 1;
        text-style: bold;
    }
    /* Local / remote session badge: green locally, orange-red over SSH so you never mistake a server for
       your own machine. */
    #session-badge {
        width: auto;
        height: 3;
        padding: 0 1;
        margin-left: 1;
        content-align: center middle;
        text-style: bold;
        color: #ffffff;
    }
    #session-badge.-local {
        background: #1f6f3a;
        border: round #4fbf73;
    }
    #session-badge.-remote {
        background: #b4380e;
        border: round #ff9a5c;
    }
    #nav-location-wrap {
        width: 1fr;
        height: auto;
        align: center middle;
    }
    /* The page you're on, centred in a coloured box. */
    #nav-location {
        width: auto;
        padding: 0 2;
        background: #7e3fb4;
        color: #ffffff;
        text-style: bold;
        border: round #b783e6;
    }
    #btn-help, #btn-about {
        min-width: 10;
        margin-left: 1;
    }
    .help-box {
        height: 90%;
    }
    #help-scroll {
        height: 1fr;
        min-height: 5;
        overflow-y: auto;
    }
    #home-status {
        height: 1fr;
        min-height: 5;
        overflow-y: auto;
    }
    #view-docker-body, #view-podman-body {
        height: 1fr;
        overflow-y: auto;
    }
    #home-health, #home-syncs {
        height: auto;
    }
    #notify-info {
        height: 1fr;
    }
    #home-running {
        height: auto;
    }
    #home-md {
        height: auto;
        margin: 0 1;
    }
    #btn-check-current-deps {
        text-style: bold;
    }
    #btn-check-current-deps.dep-ok {
        background: $success-darken-2;
        color: $text;
    }
    #btn-check-current-deps.dep-warn {
        background: $warning-darken-2;
        color: $text;
    }
    #btn-check-current-deps.dep-flash-red {
        background: $error;
        color: $text;
    }
    #btn-check-current-deps.dep-flash-yellow {
        background: $warning;
        color: $background;
    }
    #content-switcher {
        height: 1fr;
    }
    .view-pane {
        height: 1fr;
        padding: 0 1;
    }
    .toolbar {
        height: auto;
        margin: 1 0;
        align: left middle;
    }
    .toolbar Button {
        margin-right: 1;
        min-width: 6;
    }
    /* Textual doesn't wrap rows of buttons; anything past the right edge used to be cut off.
       Let toolbars scroll sideways on narrow terminals so every button stays reachable. */
    .toolbar, .modal-buttons {
        overflow-x: auto;
        overflow-y: hidden;
        scrollbar-size-horizontal: 1;
    }
    .section-header {
        text-style: bold;
        color: $accent;
        margin-top: 1;
    }
    #log-unit-select {
        width: 34;
        margin-right: 1;
    }
    .inline-chk {
        width: auto;
        margin-right: 1;
        border: none;
        padding: 0 1;
    }
    #log-viewer {
        height: 1fr;
        border: solid $primary;
        background: $surface-darken-1;
        padding: 0 1;
    }
    #log-selectable, #snap-text {
        height: 22;
        border: solid $accent;
        background: $surface-darken-1;
    }
    .hidden {
        display: none;
    }
    .form-browse-row { height: auto; }
    .form-browse-row Input { width: 1fr; }
    .form-browse-row Button { width: auto; min-width: 12; }
    .ns-install { height: auto; }
    #status-bar {
        dock: bottom;
        height: 1;
        background: $primary-darken-2;
        color: $text;
        padding: 0 1;
    }
    #syncs-table {
        height: 1fr;
        min-height: 8;
    }
    /* (a small window: what doesn't fit is scrolled to. The sync jobs had no line left, and Save couldn't be reached) */
    #view-settings, #view-osalerts, #view-syncs {
        overflow-y: auto;
    }
    #active-jobs-table {
        height: 10;
        border: solid $warning;
    }
    #zfs-pools-table, #btrfs-fs-table {
        height: 8;
        border: solid $primary;
    }
    DataTable {
        height: 1fr;
    }
    .hint {
        color: $text-muted;
        margin-top: 1;
        width: 100%;
    }
    /* Labels size to their text by default, so long page headers were cut off at the edge. */
    .view-pane > Label {
        width: 100%;
    }
    .form-text {
        height: 14;
        border: solid $accent;
        background: $surface-darken-1;
    }
    #disc-remote {
        width: 34;
        margin-right: 1;
    }
    #disc-path {
        width: 1fr;
        margin-right: 1;
    }
    .sync-kind {
        width: 34;
        margin-right: 1;
    }
    .sync-path {
        width: 1fr;
        margin-right: 1;
    }
    .sync-browse {
        width: auto;
    }

    /* ---------- Windows 95 / 98 theme extras ---------- */
    App.-win95 Screen {
        background: #008080;
    }
    App.-win95 Header {
        background: #000080;
        color: #ffffff;
        text-style: bold;
    }
    App.-win95 #top-nav-bar {
        background: #c0c0c0;
        border-bottom: solid #808080;
    }
    App.-win95 .view-pane {
        background: #c0c0c0;
        color: #000000;
        margin: 1 1 0 1;
        border-top: solid #ffffff;
        border-left: solid #ffffff;
        border-bottom: solid #404040;
        border-right: solid #404040;
    }
    App.-win95 Button {
        background: #c0c0c0;
        color: #000000;
        text-style: none;
        border-top: solid #ffffff;
        border-left: solid #ffffff;
        border-bottom: solid #404040;
        border-right: solid #404040;
    }
    App.-win95 Button:hover {
        background: #d4d0c8;
    }
    App.-win95 Button:focus {
        text-style: bold underline;
    }
    App.-win95 Button.-active {
        border-top: solid #404040;
        border-left: solid #404040;
        border-bottom: solid #ffffff;
        border-right: solid #ffffff;
    }
    App.-win95 Button:disabled {
        color: #808080;
    }
    App.-win95 Input, App.-win95 TextArea, App.-win95 SelectCurrent {
        background: #ffffff;
        color: #000000;
        border-top: solid #808080;
        border-left: solid #808080;
        border-bottom: solid #ffffff;
        border-right: solid #ffffff;
    }
    App.-win95 Input:focus, App.-win95 TextArea:focus, App.-win95 Select:focus > SelectCurrent {
        border-top: solid #000000;
        border-left: solid #000000;
    }
    App.-win95 SelectOverlay {
        background: #ffffff;
        color: #000000;
        border: solid #000000;
    }
    App.-win95 DataTable {
        background: #ffffff;
        color: #000000;
    }
    App.-win95 DataTable > .datatable--header {
        background: #c0c0c0;
        color: #000000;
        text-style: bold;
    }
    App.-win95 DataTable > .datatable--cursor {
        background: #000080;
        color: #ffffff;
    }
    App.-win95 Checkbox {
        background: #c0c0c0;
        color: #000000;
    }
    App.-win95 #modal-box, App.-win95 #modal-box-wide {
        background: #c0c0c0;
        color: #000000;
        border-top: thick #ffffff;
        border-left: thick #ffffff;
        border-bottom: thick #404040;
        border-right: thick #404040;
    }
    /* Dialog titles look like a Windows title bar. */
    App.-win95 .modal-title {
        width: 100%;
        background: #000080;
        color: #ffffff;
        padding: 0 1;
    }
    App.-win95 #session-badge.-local {
        border: solid #ffffff;
    }
    App.-win95 #session-badge.-remote {
        border: solid #ffffff;
    }
    App.-win95 #nav-location {
        background: #000080;
        color: #ffffff;
        border: solid #ffffff;
    }
    App.-win95 #nav-menu-box {
        background: #c0c0c0;
        border-top: solid #ffffff;
        border-left: solid #ffffff;
        border-bottom: solid #404040;
        border-right: solid #404040;
    }
    App.-win95 .nav-cat, App.-win95 .nav-tool, App.-win95 .nav-back {
        background: #c0c0c0;
        color: #000000;
        border: none;
    }
    App.-win95 .nav-cat:hover, App.-win95 .nav-tool:hover, App.-win95 .nav-cat:focus,
    App.-win95 .nav-tool:focus, App.-win95 .nav-back:hover, App.-win95 .nav-back:focus {
        background: #000080;
        color: #ffffff;
    }
    App.-win95 .hint, App.-win95 .check-hint {
        color: #404040;
    }
    App.-win95 .section-header {
        color: #000080;
    }
    App.-win95 #status-bar {
        background: #c0c0c0;
        color: #000000;
        border-top: solid #808080;
    }
    App.-win95 RichLog {
        background: #ffffff;
        color: #000000;
    }
    #theme-list {
        height: auto;
        max-height: 24;
        overflow-y: auto;
    }
    #btn-theme {
        min-width: 10;
        margin-left: 1;
    }
    #prog-table {
        height: 1fr;
        min-height: 8;
    }
    #upd-changelog {
        height: 1fr;
        border: solid $primary;
    }
    #btn-update-available {
        margin-left: 1;
    }
    #btn-fav-toggle {
        min-width: 5;
        width: 5;
        margin-left: 1;
    }
    .nav-hint {
        padding: 1 1 0 1;
    }
    .form-paths {
        height: 6;
        border: solid $accent;
    }
    .check-hint {
        color: $text-muted;
        padding: 0 0 1 4;
    }
    #s-watch {
        width: 1fr;
    }
    #s-sched {
        width: 40;
        margin-right: 1;
    }
    #s-cron {
        width: 1fr;
    }
    #cfg-scripts-dir {
        width: 1fr;
        margin-right: 1;
    }
    #m-subpath {
        width: 1fr;
        margin-right: 1;
    }
    #m-browse {
        width: auto;
    }
    #m-preset-desc {
        margin-top: 0;
        margin-bottom: 1;
    }
    #cfgbak-source {
        width: 34;
        margin-right: 1;
    }
    #cfgbak-folder {
        width: 1fr;
        margin-right: 1;
    }
    #cfgbak-archives-table {
        height: 8;
        border: solid $primary;
    }
    #disc-target {
        width: 1fr;
        padding: 1 1 0 1;
    }
    .ns-row {
        height: auto;
        width: 100%;
        margin-bottom: 1;
    }
    .ns-row.hidden {
        display: none;
    }
    /* Needs the #modal-box-wide prefix to beat the "dialog labels fill the width" rule. */
    #modal-box-wide .ns-label {
        width: 14;
        padding: 1 1 0 0;
    }
    /* Small inline labels inside dialog rows must stay their natural size; at full width they
       overflowed the row and caused sideways scrollbars. */
    #modal-box .inline-chk, #modal-box-wide .inline-chk {
        width: auto;
    }
    #ns-net, #ns-port-choice, #ns-cidr, #ns-ports, #ns-user, #ns-host {
        width: 1fr;
    }
    #cp-src-kind, #cp-dst-kind, #cp-src-path, #cp-dst-path {
        width: 1fr;
        margin-right: 1;
    }
    #cp-preview {
        width: 100%;
        margin: 1 0;
    }
    .ns-actions {
        align: left middle;
        margin-top: 0;
        margin-bottom: 1;
    }
    #ns-progress {
        width: 100%;
    }
    #ns-status {
        width: 100%;
    }
    #ns-table {
        height: 12;
        border: solid $primary;
    }

    #fb-current, #fb-status {
        width: 100%;
    }
    #fb-input {
        width: 1fr;
    }
    #fb-table {
        height: 16;
        border: solid $primary;
    }
    #disc-depth {
        width: 8;
        margin-right: 1;
    }
    #disc-progress-row {
        height: auto;
        margin-bottom: 1;
    }
    #disc-progress {
        width: 1fr;
        margin-right: 2;
    }
    #disc-progress-label {
        width: 100%;
        margin-bottom: 1;
    }
    #zsnap-table, #bsnap-table, #cz-images-table {
        height: 1fr;
    }
    #perm-info {
        height: 1fr;
    }
    #wg-peers-table {
        height: 10;
        border: solid $primary;
    }
    #health-table {
        height: 1fr;
    }
    #health-detail {
        height: 14;
    }
    #perm-path {
        width: 1fr;
    }
    #zsched-table, #bsched-table, #cz-locs-table, #cfgbak-sched-table {
        height: 8;
        border: solid $primary;
    }
        .ssh-tabs { height: auto; margin-bottom: 1; }
    .ssh-tabs Button { margin-right: 1; min-width: 12; }
"""

    # (a narrow terminal — 80 columns, a phone over SSH: the top bar's less-used buttons step aside; Theme and About
    # stay one Ctrl+P search away)
    HORIZONTAL_BREAKPOINTS = [(0, "-narrow"), (110, "-wide")]
    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("m", "open_menu", "Menu"),
        Binding("h", "go_home", "Home"),
        Binding("f1", "show_help", "Help"),
        # (Textual's own "palette" hint means nothing to most people: it finds any page or action by typing)
        Binding("ctrl+p", "command_palette", "Search actions", priority=True),
        Binding("r", "refresh_all", "Refresh"),
        Binding("slash", "find_in_table", "Find", show=False),
        Binding("p", "show_progress", "Progress", show=False),
        Binding("asterisk", "toggle_fav_page", "★ Favorite", show=False),
        # Work everywhere, even while typing in a text box or with a dialog open.
        Binding("ctrl+q", "quit", "Quit", show=False, priority=True),
        Binding("ctrl+r", "refresh_all", "Refresh", show=False, priority=True),
        Binding("escape", "leave_field", "Leave field", show=False),
    ]

    def call_from_thread(self, callback, *args, **kwargs):  # type: ignore[override]
        """A background job's result arriving while the app is closing still runs (it may save settings), but its
        page, the status bar or the screens may already be gone: "not found" is then ignored instead of crashing the
        app on its way out."""
        from textual._callback import invoke
        from textual.app import ScreenStackError

        def closing() -> bool:
            return self._exit or not self.is_running     # (is_running goes False as shutting down starts)

        async def guarded():
            try:
                return await invoke(functools.partial(callback, *args, **kwargs))
            except (NoMatches, ScreenStackError):
                if closing():
                    return None
                raise
        return super().call_from_thread(guarded)

    def query_one(self, selector, expect_type=None):  # type: ignore[override]
        """App code only ever targets widgets on the main screen.

        App.query_one() searches the *active* screen, so while any dialog was open, timers and
        background-scan callbacks (progress strip, active-jobs table, scan results) couldn't find
        their widgets and raised NoMatches, which crashes a Textual app.
        """
        stack = self.screen_stack
        if not stack:
            # (the app is closing: a late result has nothing left to show in — "not there", which every caller
            # already handles, instead of a ScreenStackError that nobody expects)
            raise NoMatches(f"No nodes match {selector!r}: the app is closing")
        base = stack[0]
        try:
            if expect_type is None:
                return base.query_one(selector)
            return base.query_one(selector, expect_type)
        except NoMatches:
            # A page that hasn't been opened yet isn't mounted (LazyPane): its widgets exist all the same, and
            # what's set on them now shows up when the page is built.
            hit = self.__dict__.get("_lazy_index", {}).get(selector[1:]) \
                if isinstance(selector, str) and re.fullmatch(r"#[\w-]+", selector) else None
            if hit and not hit[1].ready and (expect_type is None or isinstance(hit[0], expect_type)):
                return hit[0]
            raise

    def _build_view(self, view_id: str) -> None:
        """Build a page the first time it's needed (start-up only builds the page you see)."""
        try:
            pane = self.query_one(f"#{view_id}")
        except NoMatches:
            return
        if isinstance(pane, LazyPane):
            pane.build()

    def _when_mounted(self, widget, fn) -> None:
        """Run fn once `widget` is mounted (at once if it is) — for the few calls that need a mounted widget,
        like Select.set_options. A later call for the same widget replaces an earlier one that's still waiting."""
        if widget.is_mounted:
            fn()
            return
        self.__dict__.setdefault("_mount_waiters", {})[id(widget)] = (widget, fn)
        self.set_timer(0.2, self._run_mount_waiters)      # (a page being built right now is ready in a moment)

    def _run_mount_waiters(self) -> None:
        """Called when a page has been built (and shortly after a call was queued)."""
        waiters = self.__dict__.get("_mount_waiters", {})
        for key, (w, fn) in list(waiters.items()):
            if w.is_mounted:
                del waiters[key]
                try:
                    fn()
                except Exception as e:  # noqa: BLE001
                    self.set_status(f"⚠️ {e}")

    @contextmanager
    def suspend(self):
        """Mark intentional pauses (sudo, ssh-copy-id…) so the freeze recorder ignores them. Ctrl+C there is for the program
        in the terminal: asyncio took it as "end the app" too. (A handler that does nothing, not SIG_IGN: programs started
        here would inherit that one, and couldn't be stopped.)"""
        self._in_suspend = True
        main = threading.current_thread() is threading.main_thread()
        old = signal.getsignal(signal.SIGINT)
        try:
            with super().suspend():
                if main:
                    signal.signal(signal.SIGINT, lambda *_a: None)
                try:
                    yield
                finally:
                    if main:
                        signal.signal(signal.SIGINT, old if old is not None else signal.SIG_DFL)
        finally:
            self._in_suspend = False
            self._heartbeat = time.monotonic()

    FREEZE_LOG = CONFIG_DIR / "freeze-reports.log"
    FREEZE_THRESHOLD_SECONDS = 8.0

    def _beat(self) -> None:
        now = time.monotonic()
        if self._freeze_started is not None:
            lasted = now - self._freeze_started
            self._freeze_started = None
            self.notify(f"The screen was unresponsive for about {lasted:.0f}s. Details were saved to "
                        f"{self.FREEZE_LOG} — please share that file.", severity="warning", timeout=12)
        self._heartbeat = now

    def _start_freeze_watchdog(self) -> None:
        """Background thread: if the UI loop stops ticking, record where every thread is stuck."""
        self.set_interval(1.0, self._beat)
        import weakref
        ref = weakref.ref(self)

        def watch() -> None:
            # (it holds the app only weakly and ends with it: it kept every app alive, and in a process that runs several, as the
            # tests do, they piled up (a 4.7 GB test worker, 2026-12-25); an app that had ended was also reported as frozen)
            app = None
            while True:
                app = None          # (not held while it sleeps)
                time.sleep(1.0)
                app = ref()
                if app is None or not app.is_running:
                    return
                lag = time.monotonic() - app._heartbeat
                if app._in_suspend or lag < app.FREEZE_THRESHOLD_SECONDS or app._freeze_started is not None:
                    continue
                app._freeze_started = app._heartbeat
                if SELF_TEST:       # (a slow computer, said on screen; no report written)
                    continue
                try:
                    app.FREEZE_LOG.parent.mkdir(parents=True, exist_ok=True)
                    with open(app.FREEZE_LOG, "a") as fh:
                        fh.write(f"\n===== UI unresponsive for {lag:.1f}s at {datetime.now():%Y-%m-%d %H:%M:%S} "
                                 f"(view: {app.current_view}) =====\n")
                        fh.flush()
                        faulthandler.dump_traceback(file=fh, all_threads=True)
                except Exception:
                    pass

        threading.Thread(target=watch, name="freeze-watchdog", daemon=True).start()

    def _focus_firstrun(self) -> None:
        try:   # (the app may be closing already, or another window is open: then not)
            if len(self.screen_stack) == 1:
                b = self.query_one("#btn-home-firstrun")
                self._when_mounted(b, b.focus)
        except Exception:  # noqa: BLE001
            pass

    def action_find_in_table(self) -> None:
        """/ in a table: jump to the next row with this text (rows are never hidden — Enter on a row must stay on the
        item it shows)."""
        t = self.focused if isinstance(self.focused, DataTable) else None
        if t is None or not t.row_count:
            self.set_status("Find (/): move to a table first (Tab).")
            return

        def go(v: dict | None) -> None:
            q = str((v or {}).get("q") or "").strip().lower()
            if not q:
                return
            self._find_q = q
            self._find_next(t)
        self.push_screen(FormModal("🔎 Find in this table", [
            {"kind": "input", "id": "q", "label": "Text to find (the next match from the current row):",
             "value": getattr(self, "_find_q", "")}], "Find", "primary"), go)

    def _find_next(self, t) -> None:
        q, n = getattr(self, "_find_q", ""), t.row_count
        for step in range(1, n + 1):
            i = (t.cursor_row + step) % n
            try:
                cells = t.get_row_at(i)
            except Exception:  # noqa: BLE001
                continue
            if any(q in str(getattr(c, "plain", c)).lower() for c in cells):
                t.move_cursor(row=i)
                self.set_status(f"🔎 '{q}': row {i + 1} of {n} — / then Enter for the next one")
                return
        self.set_status(f"🔎 '{q}': not in this table")

    def action_refresh_all(self) -> None:
        # 'r' was bound to "refresh_all" but no action_refresh_all existed, so it did nothing.
        self.refresh_all()
        if self.current_view in ("view-zfs", "view-btrfs"):
            pass  # refresh_all already rescans the visible filesystem view
        elif self.current_view == "view-syncs":
            self.refresh_active_jobs_table()
        else:
            self._on_extra_view_opened(self.current_view)
        self.set_status(f"🔄 Refreshed ({datetime.now():%H:%M:%S}).")

    def action_go_home(self) -> None:
        """h: back to the home page (not while a dialog is open)."""
        if len(self.screen_stack) > 1:
            return
        if self.current_view != "view-home":
            self._switch_to_view("view-home")
        self.set_status("🏠 Home")

    def action_leave_field(self) -> None:
        """Esc: step out of a text box / dropdown so single-key shortcuts (q, r) work again."""
        if isinstance(self.screen, ModalScreen):
            return
        self._focus_view_table(self.current_view)

    def _focus_view_table(self, view_id: str) -> None:
        """Put focus on the view's main table.

        After choosing a utility from the top dropdowns, focus stayed on the dropdown (or on a
        text box), which swallowed 'q'/'r'. A table doesn't use those keys.
        """
        try:
            pane = self.query_one(f"#{view_id}")
            tables = list(pane.query(DataTable))
            if tables:
                tables[0].focus()
            else:
                self.screen_stack[0].set_focus(None)
        except Exception:
            pass

    def __init__(self):
        super().__init__()
        self.state = load_state()
        if os.environ.get("SSH_CONNECTION") or os.environ.get("BM_LOW_BW") == "1":
            self.animation_level = "none"   # (over SSH: no animations — every frame crosses the network)
        self.remotes_list: list[dict] = []
        self.active_jobs: list[dict] = []
        self.zfs_pools: list[dict] = []
        self.zfs_datasets: list[dict] = []
        self.btrfs_filesystems: list[dict] = []
        self.btrfs_subvolumes: list[dict] = []
        self.btrfs_mounts: list[dict] = []
        self.current_view: str = "view-home"
        self._dep_report: dict = {}
        self._dep_flashing = False
        self._core_env_problems: list[str] | None = None
        self.journal_proc: asyncio.subprocess.Process | None = None
        self.file_proc: asyncio.subprocess.Process | None = None
        self.log_streaming: bool = True
        self.tail_sync_files: bool = True
        self.select_mode: bool = False
        self.selected_log_unit: str = "ALL"
        self.raw_log_buffer: deque[str] = deque(maxlen=2500)
        self._log_pending: list[str] = []
        self._heartbeat = time.monotonic()
        self._in_suspend = False
        self._freeze_started: float | None = None
        self._freeze_reported_at: float | None = None

    def _ns_install_note(self, pid: str) -> ComposeResult:
        """For a page whose code is a downloadable module: what it is, and a button that installs it (shown only
        while the module isn't loaded)."""
        mid = PLUGINS[pid]["module"]
        with Vertical(classes="ns-install") as box:
            box.display = mid not in NS_LOADED
            yield Label(f"These pages come in an optional module, {MODULE_INDEX[mid]['title']}: "
                        f"{MODULE_INDEX[mid]['about']} It's downloaded from GitHub only when you want it, and "
                        "checked against this version's fingerprint before it runs.", classes="hint")
            yield Button(f"📦 Install the {MODULE_INDEX[mid]['title']} module…", variant="success",
                         id=f"btn-mod-install-{pid}")

    # ----- settings from an older version: their job files are written again by this one (2026.12.10.132) -----
    # The patches that once updated old job scripts in place are gone (the last version with them is the git tag
    # bridge-1): today's generators write everything they used to add. An older setup is asked once to rewrite its
    # job files; when that went through cleanly, the settings are stamped with the current format.
    def _settings_format_check(self, after_restore: bool = False) -> None:
        if kit_restore_left():      # (writing the job files turns timers on, over files that may be half: asked at the next start)
            return
        if DEMO or int(self.state.get("settings_format") or 0) >= SETTINGS_FORMAT or not has_job_files(self.state):
            if not DEMO and not has_job_files(self.state) and int(self.state.get("settings_format") or 0) < SETTINGS_FORMAT \
                    and not job_scripts_on_disk():
                self.state["settings_format"] = SETTINGS_FORMAT     # (no jobs, no old job scripts: nothing to rewrite)
                save_state(self.state)
            return
        self._confirm("📦 Settings from an older version",
                      ("The restored settings" if after_restore else "Your settings") +
                      " come from an older backupmanager. Its job scripts and timers are written again with this "
                      "version, so every fix since then reaches them — your jobs, settings and backups stay exactly as "
                      "they are (a file you edited by hand is kept as a copy next to it); where a job works differently now, "
                      "you're told afterwards. Real-time syncs restart "
                      "(a copy that's running stops and goes on at the next change).\n\nUntil then, older job "
                      "scripts keep running as they are; the 🩺 Setup Doctor reminds you."
                      + ("\n\nBackrest plans and root syncs need your sudo password." if state_has_root_jobs(
                          self.state) else ""), "🔄 Rewrite Them Now", self._settings_format_rewrite, "primary")

    @work(thread=True, exclusive=True, group="emptied-look")
    def _emptied_look(self) -> None:
        """At the start: files of your jobs that a power cut left empty. Those jobs don't run, and nothing else would say so."""
        if DEMO or int(self.state.get("settings_format") or 0) < SETTINGS_FORMAT:      # (asked to write them all again already)
            return
        try:
            rows = emptied_files(self.state)
        except Exception:  # noqa: BLE001 — an odd setting must not end the app
            debug_swallowed("emptied files")
            return
        if rows:
            self.call_from_thread(self._emptied_say, rows)

    def _emptied_say(self, rows: list[dict]) -> None:
        again = sorted((r for r in rows if not r["secret"]), key=lambda r: not r["main"])      # (what stops a whole job first)
        text = "\n".join(f"  • {r['title']}: {emptied_text(r)}" for r in (again + [r for r in rows if r["secret"]])[:12]) + (
            f"\n  … and {len(rows) - 12} more (🩺 Setup Doctor lists them all)" if len(rows) > 12 else "")
        pw = "\n\nA password can't be made again here: put it back in its file (it's on your recovery sheet / in your password manager)." \
            if len(again) < len(rows) else ""
        if not again:
            self._result("⚡ An empty password file", False, text + pw)
            return
        self._confirm("⚡ Some of your jobs don't run", "These files are there but empty, or gone. That's what a power cut (or a crash) right after "
                      f"saving leaves:\n\n{text}\n\nThey can be written again from your settings now. Your backups and settings are whole, "
                      "nothing in them is changed." + (" Your sudo password is asked for: root runs some of them." if rewrite_needs_root(
                          self.state) else "") + pw, "🔄 Write Them Again", lambda: self._settings_format_rewrite("⚡ Your jobs' files"), "primary")

    def _settings_format_rewrite(self, title: str = "🔄 Job files from an older version") -> None:
        root = rewrite_needs_root(self.state)
        root_ok = self._prime_sudo() if root else True
        self.set_status("🔄 Writing every job's files with this version…")

        def work() -> None:
            notes = rewrite_all_job_files(self.state, root_ok if root else False)
            clean = root_ok and not any(x.startswith("⚠️") for x in notes)
            self.call_from_thread(done, clean, notes)

        def done(clean: bool, notes: list[str]) -> None:
            if clean:
                self.state["settings_format"] = SETTINGS_FORMAT
                log_activity("Settings", f"Job files rewritten; settings at format {SETTINGS_FORMAT}", " ".join(notes))
            save_state(self.state)
            self._result(title, clean, " ".join(notes) + (
                "" if clean else "\n\nNot everything went through — 🩺 Setup Doctor › 🔄 Rewrite All Job Files tries "
                "again (sudo is needed for root jobs)."))
        self._root_commands_first(root and root_ok, lambda: self.run_worker(work, thread=True, group="format-rewrite"))

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="top-nav-bar"):
            yield Button(NAV_MENU_BUTTON, variant="primary", id="nav-menu")
            sess = session_info()
            yield Label(session_badge_text(sess), id="session-badge", classes="-remote" if sess["remote"] else "-local")
            with Horizontal(id="nav-location-wrap"):
                yield Label(nav_location("view-home"), id="nav-location")
            yield Button("☆", id="btn-fav-toggle")
            yield Button("Checking dependencies…", id="btn-check-current-deps")
            yield Button("⬆ Update", variant="success", id="btn-update-available", classes="hidden")
            yield Button("⏳ Running", variant="warning", id="btn-tasks-running", classes="hidden")
            yield Button("🎨 Theme", id="btn-theme")
            yield Button("❓ Help", id="btn-help")
            yield Button("📘 About", id="btn-about")

        with ContentSwitcher(initial="view-home", id="content-switcher"):
            with LazyPane(id="view-home", classes="view-pane"):
                with Vertical(id="help-scroll"):
                    yield Markdown(help_for("view-home"), id="home-md")
                with VerticalScroll(id="home-status"):
                    yield Label("⚡ Running now: nothing", id="home-running-label", classes="section-header")
                    yield DataTable(id="home-running")
                    with Horizontal(classes="toolbar", id="home-running-bar"):
                        yield Button("📈 Show Progress", variant="primary", id="btn-home-progress")
                        yield Button("⏹ Stop Selected…", variant="error", id="btn-home-stop")
                    yield Label("📋 Backup health", id="home-health-label", classes="section-header")
                    yield DataTable(id="home-health")
                    yield Label("🔁 Sync jobs", id="home-syncs-label", classes="section-header")
                    yield DataTable(id="home-syncs")
                with Horizontal(classes="toolbar"):
                    # The three things Home is for (the trim): getting a file back is what people come here for
                    # under stress — first, one press away. Everything else is in ≡ Menu.
                    yield Button("♻️ Get a File Back…", variant="success", id="btn-home-restore")
                    yield Button("🚀 Set Up a Backup…", id="btn-home-firstrun")
                    yield Button("🛟 Am I Protected?", variant="primary", id="btn-home-protected")
            with LazyPane(id="view-remotes", classes="view-pane"):
                with Horizontal(classes="toolbar"):
                    yield Button("⚙️ Remote Setup — add / edit / rename / classic rclone config…", variant="primary",
                                 id="btn-rclone-config")
                    yield Button("🗂️ Mount Selected Remote…", variant="success", id="btn-remote-mount")
                    yield Button("🔁 Sync Selected Remote…", variant="success", id="btn-remote-sync")
                    yield Button("📂 Browse Selected Remote…", variant="primary", id="btn-remote-browse")
                    yield Button("🔎 Find Backups on Selected Remote…", variant="primary", id="btn-remote-find-backups")
                    yield Button("🔐 Add Encryption to Selected Remote…", id="btn-remote-crypt")
                    yield Button("- Remove Selected Remote", variant="error", id="btn-del-remote")
                    yield Button("Scan Existing Mount & Sync Services", variant="success", id="btn-scan-services")
                    yield Button("Scan All Dependencies", variant="warning", id="btn-scan-deps")
                    yield Button("Refresh", id="btn-refresh-remotes")
                yield DataTable(id="remotes-table")
                yield Label("What uses the highlighted remote:", classes="section-header")
                yield TextArea("Highlight a remote to see its mounts, sync jobs and backups.", read_only=True,
                               show_line_numbers=False, soft_wrap=True, id="remote-usage")

            with LazyPane(id="view-mounts", classes="view-pane"):
                with Horizontal(classes="toolbar"):
                    yield Button("+ Add Mount", variant="success", id="btn-add-mount")
                    yield Button("Edit & Optimize Selected", variant="warning", id="btn-edit-mount")
                    yield Button("Scan & Fix Stale Mounts", variant="warning", id="btn-fix-stale-mounts")
                    yield Button("Inspect Crash Reasons", variant="primary", id="btn-diagnose-mounts")
                    yield Button("- Remove Selected", variant="error", id="btn-del-mount")
                    yield Button("Start / Restart", variant="primary", id="btn-start-mount")
                    yield Button("Stop", id="btn-stop-mount")
                    yield Button("↩ Bring Back a Removed Job…", id="btn-trash-open-mount")
                yield DataTable(id="mounts-table")

            with LazyPane(id="view-syncs", classes="view-pane"):
                with Horizontal(classes="toolbar"):
                    yield Button("+ Add Sync Job", variant="success", id="btn-add-sync")
                    yield Button("Edit Job", variant="primary", id="btn-edit-sync")
                    yield Button("- Remove Job", variant="error", id="btn-del-sync")
                    yield Button("🧨 Remove & Wipe Remote…", variant="error", id="btn-sync-wipe")
                    yield Button("▶ Sync Selected Now", variant="primary", id="btn-sync-now")
                    yield Button("Rebuild Two-Way Baseline…", variant="warning", id="btn-bisync-resync")
                    yield Button("🧷 Create Missing .sync Markers", variant="warning", id="btn-sync-markers")
                    yield Button("Audit & Optimize", variant="warning", id="btn-audit-sync")
                    yield Button("↩ Bring Back a Removed Job…", id="btn-trash-open-sync")
                with Horizontal(classes="toolbar"):
                    yield Label("Sync jobs: checking...", id="sync-svc-status-label")
                    yield Button("🔄 Restart Selected Real-time Job", variant="primary", id="btn-restart-sync")
                    yield Button("📜 View Script", id="btn-sync-viewscript")
                    yield Button("🔍 Re-check Markers", id="btn-sync-checkmarkers")
                    yield Button("🧷 .sync Markers of the Job…", id="btn-sync-jobmarkers")
                    yield Button("🛟 Lost .sync Markers…", variant="warning", id="btn-sync-lost")
                with Horizontal(classes="toolbar"):
                    yield Button("📋 Copy Files…", variant="success", id="btn-copy-files")
                    yield Label("[dim]One-off rclone copy between any local folder or remote — browse or type "
                                "both paths. Nothing is deleted at the destination.[/dim]", classes="inline-chk")
                yield DataTable(id="syncs-table")

                yield Label("⚡ Active Running Sync Jobs (Live RC Telemetry — Refreshes every 2s):", classes="section-header")
                with Horizontal(classes="toolbar"):
                    yield Button("Safely Stop Selected Job (SIGINT)", variant="error", id="btn-stop-active-job")
                    yield Button("Safely Stop All Active Jobs", variant="warning", id="btn-stop-all-jobs")
                    yield Button("Refresh Jobs", id="btn-refresh-jobs")
                yield DataTable(id="active-jobs-table")

            with LazyPane(id="view-settings", classes="view-pane"):
                yield Label("[dim]Discord and other alerts: 🔔 Notifications (💬 Discord Webhooks, 📋 Who Alerts "
                            "Where).[/dim]")
                yield Label("Default wait after the last local change before syncing, seconds (jobs can override):")
                yield Input(value=str(self.state["settle_seconds"]), id="cfg-settle")
                yield Label("Default 'sync anyway after' while files keep changing, seconds (jobs can override):")
                yield Input(value=str(self.state["max_wait_seconds"]), id="cfg-maxwait")
                yield Label("Default remote check interval for real-time jobs that watch a remote side, seconds "
                            "(e.g. 900 = 15m, 0 = never; jobs can override):")
                yield Input(value=str(self.state.get("bisync_poll_seconds", 900)), id="cfg-bisync-poll")
                yield Label("One-way mirrors stop before deleting more than this many files in Path 2 in one run "
                            "(protects against an emptied Path 1; 0 = no limit):")
                yield Input(value=str(self.state.get("max_delete", SYNC_MAX_DELETE_DEFAULT)), id="cfg-maxdel")
                yield Label("Max Concurrent Rclone Jobs:")
                yield Input(value=str(self.state["max_concurrent_jobs"]), id="cfg-jobs")
                yield Checkbox(
                    "Automatically fix stale/blocking user mounts on TUI startup",
                    value=bool(self.state.get("auto_fix_stale_mounts", True)),
                    id="cfg-autofix-mounts",
                )
                yield Label("Folder for generated sync scripts (one rclone-sync-<job>.sh per job):")
                with Horizontal(classes="toolbar"):
                    yield Input(value=str(sync_scripts_dir(self.state)), id="cfg-scripts-dir")
                    yield Button("📂 Browse…", id="btn-settings-browse-scripts")
                yield Label("[dim]Root-scheduled jobs always keep their script in /usr/local/lib/backupmanager. "
                            "Each job's own trigger (manual, real-time or cron) is set in the job itself.[/dim]")
                yield Button("Save & Regenerate Sync Scripts", variant="primary", id="btn-save-settings")

            with LazyPane(id="view-restic", classes="view-pane"):
                with Horizontal(classes="toolbar"):
                    yield Button("+ Add Restic Backup Job", variant="success", id="btn-add-restic")
                    yield Button("✏️ Edit Jobs…", variant="primary", id="btn-edit-restic")
                    yield Button("Backup Now", variant="success", id="btn-run-restic")
                    yield Button("🔍 Find Existing Repos…", id="btn-restic-find")
                    yield Button("View Snapshots", variant="primary", id="btn-snap-restic")
                    yield Button("Prune Now", variant="warning", id="btn-prune-restic")
                    yield Button("Restore…", variant="warning", id="btn-restic-restore")
                    yield Button("🗂️ Destinations…", variant="primary", id="btn-restic-dests")
                    yield Button("🧷 .sync Markers of the Job…", id="btn-restic-markers")
                    yield Button("🔑 Password & Keys…", id="btn-restic-key")
                    yield Button("📈 Show Progress / Cancel", id="btn-restic-progress")
                    yield Button("🗄️ Pre-backup Steps (database dumps)…", id="btn-restic-presteps")
                    yield Button("🩺 Repository Check…", id="btn-restic-check")
                    yield Button("🗓 Retention Preview…", id="btn-restic-retprev")
                    yield Button("🚦 Limits & Conditions…", id="btn-restic-limits")
                    yield Button("🧪 Restore Drill…", id="btn-restic-drill")
                    yield Button("🔓 Unlock Repository…", id="btn-restic-unlock")
                    yield Button("🛠 Repair Repository…", id="btn-restic-repair")
                    yield Button("📏 Measure Repository Sizes", id="btn-restic-sizes")
                    yield Button("🔗 Use This Computer's rclone Config…", id="btn-restic-userconf")
                    yield Button("🔁 Backrest Plan: Switch to Real Paths…", id="btn-restic-brreal")
                    yield Button("📥 Import from Backrest…", variant="success", id="btn-restic-backrest")
                    yield Button("Enable / Toggle Timer", variant="primary", id="btn-toggle-restic-timer")
                    yield Button("- Remove Job", variant="error", id="btn-del-restic")
                    yield Button("↩ Bring Back a Removed Job…", id="btn-trash-open-restic")
                yield DataTable(id="restic-table")
                yield Label("[bold]🗄 Repositories[/bold] — every place the jobs above back up to. Enter on one: "
                            "check it, read its data back, see its size and locks, prune, repair, password & keys.",
                            id="restic-repos-label")
                yield DataTable(id="restic-repos-table")

            with LazyPane(id="view-zfs", classes="view-pane"):
                with Horizontal(classes="toolbar"):
                    yield Button("+ Create Dataset / Zvol", variant="success", id="btn-zfs-create")
                    yield Button("Edit Properties / Mountpoint / Tune", variant="primary", id="btn-zfs-edit")
                    yield Button("SQL OLTP Tune Preset", variant="warning", id="btn-zfs-tune-sql")
                    yield Button("Refresh ZFS", id="btn-zfs-refresh")
                with Horizontal(classes="toolbar"):
                    yield Button("🗄 New Pool…", variant="success", id="btn-zfs-newpool")
                    yield Button("🩺 Pool Status", id="btn-zfs-pstatus")
                    yield Button("🧹 Remove Missing / Unwanted Pool…", variant="error", id="btn-zfs-pexport")
                    yield Button("📥 Import a Pool…", variant="primary", id="btn-zfs-pimport")
                    yield Button("🔓 Unlock Encrypted…", variant="warning", id="btn-zfs-unlock")
                yield Label("ZFS Pools — Enter on one: status, snapshots, replicate, scrub, replace a disk:",
                            classes="section-header", id="zfs-pools-label")
                yield DataTable(id="zfs-pools-table")
                yield Label("ZFS Filesystems & Volumes — Enter on one: snapshots, replicate, back it up, limits:",
                            classes="section-header")
                yield DataTable(id="zfs-datasets-table")

            with LazyPane(id="view-btrfs", classes="view-pane"):
                with Horizontal(classes="toolbar"):
                    yield Button("🌳 New Btrfs Filesystem…", variant="success", id="btn-btrfs-newfs")
                    yield Button("+ Create Subvolume", variant="success", id="btn-btrfs-create")
                    yield Button("Edit Properties / Mountpoint / Tune", variant="primary", id="btn-btrfs-edit")
                    yield Button("SQL OLTP Tune Preset", variant="warning", id="btn-btrfs-tune-sql")
                    yield Button("Refresh Btrfs", id="btn-btrfs-refresh")
                yield Label("Btrfs Filesystems — Enter on one: snapshots, scrub schedule, new subvolume:",
                            classes="section-header", id="btrfs-fs-label")
                yield DataTable(id="btrfs-fs-table")
                yield Label("Btrfs Subvolumes & Mountpoints — Enter on one: snapshots, replicate, back it up:",
                            classes="section-header")
                yield DataTable(id="btrfs-subvols-table")

            yield from self._compose_ssh_pane()
            yield from self._compose_ssh_connect_pane()
            yield from self._compose_extra_panes()
            yield from self._compose_cfgbak_pane()
            yield from self._compose_updates_pane()
            yield from self._compose_shares_panes()
            yield from self._compose_syscheck_pane()
            yield from self._compose_rsync_pane()
            yield from self._compose_osalerts_pane()
            yield from self._compose_disks_panes()
            yield from self._compose_wg_health_panes()
            yield from self._compose_backrest_pane()
            for _vid, _mid in (("view-docker", "docker"), ("view-podman", "podman")):
                with LazyPane(id=_vid, classes="view-pane", eager=True):   # modules mount into it
                    with Vertical(id=f"{_vid}-body"):
                        yield Label(f"The {MODULE_INDEX[_mid]['title']} pages are an optional module — "
                                    f"{MODULE_INDEX[_mid]['about']}", classes="hint")
                        yield Button(f"📦 Install the {MODULE_INDEX[_mid]['title']} module…", variant="success",
                                     id=f"btn-mod-install-{_mid}")
            with LazyPane(id="view-k8s", classes="view-pane"):
                yield Label("A Kubernetes module (kubectl: contexts, namespaces, pods, deployments, logs, scale, "
                            "rollout restart) is planned. It will install from Modules like Docker and Podman.",
                            classes="hint")
            with LazyPane(id="view-recovery", classes="view-pane"):
                yield Label("[bold]🛟 Could you get your data back?[/bold] Every folder your backup and sync jobs "
                            "protect, scored against the 3-2-1 rule: 3 copies, on 2 kinds of storage, 1 off-site — "
                            "plus whether the newest backup is recent and whether a restore was ever proven. "
                            "Enter on a folder for details and fixes.", classes="hint")
                yield Label("", id="rec-summary")
                with Horizontal(classes="toolbar"):
                    yield Button("🔄 Refresh", variant="primary", id="btn-rec-refresh")
                    yield Button("📖 What's 3-2-1?", id="btn-rec-rule")
                    yield Button("🧾 Recovery Runbook (print)", id="btn-rec-sheet")
                    yield Button("✉️ Emergency Access Kit…", id="btn-rec-kit")
                    yield Button("⏱ Restore Times…", id="btn-rec-costs")
                    yield Button("💾 When Do the Destinations Fill Up?", id="btn-rec-forecast")
                    yield Button("🔑 Printable Password Page…", id="btn-rec-passwords")
                yield DataTable(id="rec-table")
                yield Label("🔍 Not backed up — places that usually matter that no job covers (Enter on one to back "
                            "it up):", classes="section-header")
                yield DataTable(id="rec-missing")
            with LazyPane(id="view-fleet", classes="view-pane"):
                yield Label("[bold]🌐 Are the backups running on all my computers?[/bold] This computer plus every "
                            "host on the SSH page (key logins only): failed jobs, backups that stopped, mounts that "
                            "are down, full disks and which backupmanager version each runs. Nothing is changed "
                            "there — it only reads systemd's status.", classes="hint")
                yield Label("", id="fleet-summary")
                with Horizontal(classes="toolbar"):
                    yield Button("🔄 Check All Now", variant="primary", id="btn-fleet-refresh")
                yield DataTable(id="fleet-table")
            with LazyPane(id="view-findfile", classes="view-pane"):
                yield Label("[bold]🔎 Find a file in any backup[/bold] — type part of its name; every version in "
                            "every backup job (restic, Backrest, Borg, Kopia, tar) and ZFS / Btrfs snapshot is "
                            "listed, newest first. Enter on one to restore it — to a separate folder, or back where "
                            "it was.", classes="hint")
                yield Label("", id="ff-summary")
                with Horizontal(classes="toolbar"):
                    yield Button("🔎 Search…", variant="primary", id="btn-ff-search")
                    yield Button("⏹ Stop Searching", id="btn-ff-stop")
                yield DataTable(id="ff-table")
            with LazyPane(id="view-exclude", classes="view-pane"):
                yield Label("[bold]🧹 Exclude advisor[/bold] — looks through what each backup job covers for big "
                            "things that rarely need backing up: caches, node_modules, Python environments, the "
                            "trash, game libraries, container images, disk images — and for backups kept inside what's "
                            "being backed up. It also spots two jobs copying the same folder to the same place. "
                            "Nothing is changed until you pick what to exclude.", classes="hint")
                yield Label("", id="ex-summary")
                with Horizontal(classes="toolbar"):
                    yield Button("🔍 Scan All Jobs", variant="primary", id="btn-ex-scan")
                    yield Button("⏹ Stop", id="btn-ex-stop")
                yield DataTable(id="ex-table")
            with LazyPane(id="view-debug", classes="view-pane"):
                yield Label("[bold]🐞 Debug report & debug mode[/bold] — when something goes wrong: one text file with "
                            "what's needed to find it, with your personal details taken out.\n\n"
                            "1. ▶ Turn debug mode on.\n"
                            "2. Do what goes wrong — e.g. 🛟 All My Backups › Enter on the job › ▶ Back up now, and "
                            "let it finish.\n"
                            "3. 📄 Make the report (tick Backrest plans if it's one of those — it asks for sudo).\n"
                            "4. Read it (it opens) and send the file. Then turn debug mode off.", classes="hint")
                yield Label("", id="dbg-status")
                with Horizontal(classes="toolbar"):
                    yield Button("▶ Turn Debug Mode On / Off", variant="primary", id="btn-dbg-toggle")
                    yield Button("📄 Make a Debug Report…", variant="success", id="btn-dbg-report")
                    yield Button("🗑 Clear the Debug Log", id="btn-dbg-clear")
            with LazyPane(id="view-rehearsal", classes="view-pane"):
                yield Label("[bold]🚑 Disaster Recovery Rehearsal[/bold] — rebuild your setup from your backups in a "
                            "throw-away VM that can't reach your network: configs and containers restored, databases "
                            "loaded from their dumps, big folders (movies, photos) read-only straight from the backup or "
                            "a sync's copy. Then everything is checked and you get a recovery report — and you can log "
                            "in and try your apps. Enter on one for more.", classes="hint")
                yield from self._ns_install_note("rehearsal")
                yield Label("", id="dr-summary", classes="ns-needs")
                with Horizontal(classes="toolbar ns-needs"):
                    yield Button("➕ Plan a Rehearsal…", variant="success", id="btn-dr-new")
                    yield Button("▶ Run It", variant="primary", id="btn-dr-run")
                    yield Button("📄 Last Report", id="btn-dr-report")
                    yield Button("🖥 Log In to the VM", id="btn-dr-ssh")
                    yield Button("🧹 End It", variant="error", id="btn-dr-down")
                yield DataTable(id="dr-table", classes="ns-needs")
            with LazyPane(id="view-uptime", classes="view-pane"):
                yield Label("[bold]🚦 Uptime Monitor[/bold] — watches containers, VMs, services, hosts and web pages "
                            "every minute, and alerts you (🔔 Notifications) when one stays down longer than you "
                            "allow — again while it stays down, and when it's back. Enter on one for more.",
                            classes="hint")
                yield from self._ns_install_note("uptime")
                yield Label("", id="up-summary", classes="ns-needs")
                with Horizontal(classes="toolbar ns-needs"):
                    yield Button("➕ Add a Monitor…", variant="success", id="btn-up-add")
                    yield Button("🔍 Find Containers & VMs…", variant="primary", id="btn-up-discover")
                    yield Button("▶ Check All Now", id="btn-up-check")
                    yield Button("▶ Start Checking", id="btn-up-start")
                    yield Button("🔔 Where Alerts Go…", id="btn-up-notify")
                with Horizontal(classes="toolbar ns-needs"):
                    yield Button("✅ What's Checked…", id="btn-up-switches")
                    yield Button("📄 Health Report…", id="btn-up-report")
                    yield Button("🌐 Status Web Page (opt-in)…", id="btn-up-web")
                yield DataTable(id="up-table", classes="ns-needs")
            with LazyPane(id="view-vms", classes="view-pane"):
                yield Label("[bold]🖥 Virtual machines[/bold] — every libvirt / KVM VM on this computer, and whether a "
                            "backup really protects it: made still during the backup (so the copy boots), its disks "
                            "and definition copied. Enter on one to back it up or restore it.", classes="hint")
                yield Label("", id="vm-summary")
                with Horizontal(classes="toolbar"):
                    yield Button("🛡 Back Up Selected VM…", variant="success", id="btn-vm-protect")
                    yield Button("♻️ Restore Selected VM…", variant="primary", id="btn-vm-restore")
                    yield Button("🔄 Refresh", id="btn-vm-refresh")
                yield DataTable(id="vm-table")
            with LazyPane(id="view-backups", classes="view-pane"):
                yield Label("[bold]📋 All my backups[/bold] — every job, whatever tool makes it: what it protects, "
                            "where it goes, when it runs, and how it's doing. Enter on one for everything you can do "
                            "with it.", classes="hint")
                yield Label("", id="hub-summary")
                with Horizontal(classes="toolbar"):
                    yield Button("➕ New Backup…", variant="success", id="btn-hub-new")
                    yield Button("🔎 Restore a File…", variant="primary", id="btn-hub-find")
                    yield Button("🔀 Merge Duplicates…", id="btn-hub-merge")
                    yield Button("🔄 Refresh", id="btn-hub-refresh")
                yield DataTable(id="hub-table")
            with LazyPane(id="view-syncthing", classes="view-pane"):
                yield Label("[bold]🔄 Syncthing[/bold] keeps folders the same on several devices (computers, phones, "
                            "a NAS) all the time, directly between them — no server, no cloud. It's sync, not backup: "
                            "keep backing the folder up, and keep versioning on so a deletion can be undone.",
                            classes="hint")
                yield Label("", id="st-summary")
                with Horizontal(classes="toolbar"):
                    yield Button("▶ Install & Start", variant="success", id="btn-st-start")
                    yield Button("➕ Share a Folder with a Device…", variant="primary", id="btn-st-share")
                    yield Button("🌐 Its Web Page", id="btn-st-web")
                    yield Button("🔄 Refresh", id="btn-st-refresh")
                yield DataTable(id="st-table")
            with LazyPane(id="view-servers", classes="view-pane"):
                yield Label("[bold]🏠 Destinations you run yourself[/bold] — your own restic server (append-only: "
                            "undeletable without any cloud account), a Proxmox Backup Server, a backup provider that "
                            "speaks SSH, and ZFS / Btrfs replication to another machine.", classes="hint")
                with Horizontal(classes="toolbar"):
                    yield Button("🏠 Set Up a restic Server…", variant="success", id="btn-srv-rest")
                    yield Button("📦 Proxmox Backup Server…", id="btn-srv-pbs")
                    yield Button("🏢 rsync.net / BorgBase / Hetzner…", id="btn-srv-provider")
                    yield Button("🔁 ZFS Replication…", id="btn-srv-zrep")
                    yield Button("🔁 Btrfs Replication…", id="btn-srv-brep")
                yield DataTable(id="srv-table")
            with LazyPane(id="view-seccheck", classes="view-pane"):
                yield Label("[bold]🔐 Is anything missing?[/bold] Every backup checked for the safeguards that are "
                            "recommended: an off-site copy, a separate disk, a private password kept apart from the "
                            "backup, encryption in the cloud, regular checks and restore drills, failure alerts and a "
                            "backup of these settings. 🔧 marks the ones fixed from here without touching your cloud "
                            "accounts; Enter on any row for why and how.", classes="hint")
                yield Label("", id="sec-summary")
                with Horizontal(classes="toolbar"):
                    yield Button("🔄 Check Again", variant="primary", id="btn-sec-refresh")
                    yield Button("🔧 Fix the Simple Ones…", variant="success", id="btn-sec-fix")
                yield DataTable(id="sec-table")
            with LazyPane(id="view-ransom", classes="view-pane"):
                yield Label("[bold]🔒 Could ransomware delete your backups?[/bold] Anything that takes over this "
                            "computer can delete the backups it's allowed to delete. Each destination is checked "
                            "below; Enter on one for how to protect it.", classes="hint")
                yield Label("", id="ransom-summary")
                with Horizontal(classes="toolbar"):
                    yield Button("🔄 Refresh", variant="primary", id="btn-ransom-refresh")
                    yield Button("📖 How to protect backups", id="btn-ransom-guide")
                    yield Button("🔒 Make a Cloud Copy Undeletable…", id="btn-ransom-immutable")
                yield DataTable(id="ransom-table")
            with LazyPane(id="view-schedule", classes="view-pane"):
                yield Label("[bold]📅 When everything runs[/bold] — every backup, check, restore drill, snapshot, "
                            "sync, config backup and scrub that runs by itself, over the next 7 days, and the runs "
                            "that get in each other's way. 'Usually takes' is measured from the last run when there "
                            "was one.", classes="hint")
                yield Label("", id="sched-summary")
                with Horizontal(classes="toolbar"):
                    yield Button("🔄 Refresh", variant="primary", id="btn-sched-refresh")
                yield DataTable(id="sched-table")
                yield Label("The week:", classes="section-header")
                yield TextArea("", id="sched-week", read_only=True)
            with LazyPane(id="view-doctor", classes="view-pane"):
                yield Label("[bold]🩺 Setup doctor[/bold] — checks that everything backupmanager set up still fits "
                            "together: every script and unit file exists, timers are on, mounts are up, the rclone "
                            "remotes jobs use still exist, password files are there and private, cron lines are in "
                            "place — and which files you've edited by hand. Enter on a problem to fix it.",
                            classes="hint")
                yield Label("", id="doctor-summary")
                with Horizontal(classes="toolbar"):
                    yield Button("🩺 Check Everything", variant="primary", id="btn-doctor-run")
                    yield Button("📄 All Jobs' Files (one list)", id="btn-doctor-files")
                    yield Button("🧭 Find Moved Sources & Destinations", id="btn-doctor-crumbs")
                    yield Button("🔀 Merge All Duplicate Jobs…", id="btn-doctor-mergeall")
                    yield Button("🔄 Rewrite All Job Files…", id="btn-doctor-rewrite")
                    yield Button("🐞 Debug Report / Debug Mode…", id="btn-doctor-debug")
                yield DataTable(id="doctor-table")
            with LazyPane(id="view-activity", classes="view-pane"):
                yield Label("[bold]🕘 Activity log[/bold] — every change made with this tool: jobs added, edited or "
                            "removed, settings, firewall changes, compose edits, commands run as admin. Where a copy "
                            "from before was kept, Enter on the line offers ↩ Undo.", classes="hint")
                yield Label("", id="act-summary", classes="hint")
                with Horizontal(classes="toolbar"):
                    yield Button("🔄 Refresh", variant="primary", id="btn-act-refresh")
                    yield Button("🔎 Filter…", id="btn-act-filter")
                    yield Button("🧾 Disaster-Recovery Sheet", id="btn-act-sheet")
                    yield Button("🧹 Clear Log", id="btn-act-clear")
                yield DataTable(id="act-table")
            with LazyPane(id="view-trash", classes="view-pane"):
                yield Label("[bold]↩ Removed jobs[/bold] — when you remove a mount, sync job, backup job, Backrest plan "
                            "or snapshot schedule, its settings and the files it needed (services, timers, scripts) "
                            "are copied here first. ↩ Bring Back puts the job back the way it was, timers included. "
                            "(Looking for a lost FILE? That's ♻️ Get a File Back on Home.)",
                            classes="hint")
                yield Label("", id="trash-summary", classes="hint")
                with Horizontal(classes="toolbar"):
                    yield Button("↩ Bring Back Selected", variant="success", id="btn-trash-restore")
                    yield Button("🔍 What's Inside", id="btn-trash-show")
                    yield Button("🗑 Delete Selected for Good", variant="error", id="btn-trash-delete")
                    yield Button("👁 Show All Kinds", id="btn-trash-all")
                    yield Button("⚙ Settings…", id="btn-trash-settings")
                    yield Button("🗂 Changed Files…", id="btn-trash-files")
                yield DataTable(id="trash-table")
            with LazyPane(id="view-files", classes="view-pane"):
                yield Label("[bold]🗂 Changed files[/bold] — before backupmanager changes one of your files it keeps "
                            "the [bold]original[/bold] (as it was before backupmanager touched it) next to the file "
                            "as <name>.old-<date>, and a [bold]copy of each version[/bold] in a separate folder. Look "
                            "at them, compare, put one back, or delete them. They're plain files: "
                            "'cp fstab.old-… fstab' works without this program too. Enter on a file for everything.",
                            classes="hint")
                yield Label("", id="fh-summary", classes="hint")
                with Horizontal(classes="toolbar"):
                    yield Button("📜 Versions of Selected…", variant="primary", id="btn-fh-versions")
                    yield Button("♻ Put Back a Version of Selected…", variant="success", id="btn-fh-restore")
                    yield Button("🔍 Compare Selected…", id="btn-fh-compare")
                    yield Button("💾 Save a Copy of Selected", id="btn-fh-save")
                    yield Button("💾 Save Copies of All Now", id="btn-fh-saveall")
                    yield Button("🗑 Delete Copies of Selected…", variant="error", id="btn-fh-delete")
                    yield Button("⚙ Keep Settings…", id="btn-fh-settings")
                    yield Button("↩ Removed Jobs…", id="btn-fh-trash")
                    yield Button("🔄 Refresh", id="btn-fh-refresh")
                yield DataTable(id="fh-table")
            with LazyPane(id="view-modules", classes="view-pane"):
                yield Label("[bold]🧩 Plugins[/bold] — each one adds the app's pages for something. Only plugins "
                            "that are on appear in the menu.\n[bold]Installing a plugin does NOT install the programs "
                            "it works with[/bold] (rclone, restic, Docker, ZFS…): its page checks for them when you open "
                            "it and offers to install them — only if you say yes. Downloaded plugins (Docker, Podman) "
                            "are checked against this version's SHA-256 fingerprints before they run.\n"
                            "[b]Click a plugin (or Enter)[/b] to install, turn on, turn off or remove it.",
                            classes="hint")
                with Horizontal(classes="toolbar"):
                    yield Button("🚀 Guided Setup…", variant="primary", id="btn-mod-guided")
                    yield Button("🧩 Your Own Plugins…", id="btn-mod-local")
                    yield Button("🔄 Refresh", id="btn-mod-refresh")
                yield DataTable(id="mods-table")
            with LazyPane(id="view-addon", classes="view-pane"):   # (an add-on's own page: whichever is open)
                yield Label("", id="addon-head")
                yield Label("", id="addon-intro", classes="hint")
                with Horizontal(classes="toolbar"):
                    yield Button("🧩 What It Can Do…", variant="primary", id="btn-addon-actions")
                    yield Button("🔄 Refresh", id="btn-addon-refresh")
                yield DataTable(id="addon-table")
            with LazyPane(id="view-notify", classes="view-pane"):
                yield Label("Notifications for backup failures, overdue backups and a weekly summary. Add your "
                            "Discord webhook once (💬) — every job uses it. A job can be switched off, or given its own "
                            "webhook (📋).", classes="hint")
                with Horizontal(classes="toolbar"):
                    yield Button("💬 Discord Webhooks…", variant="success", id="btn-notify-channels")
                    yield Button("📋 Who Alerts Where…", variant="primary", id="btn-notify-routes")
                    yield Button("⚙️ Configure…", variant="primary", id="btn-notify-config")
                    yield Button("🧪 Send Test", id="btn-notify-test")
                    yield Button("📰 Send Summary Now", id="btn-notify-digest")
                    yield Button("🗓 Monthly Report…", id="btn-notify-monthly")
                    yield Button("🔄 Apply to All Jobs Now", id="btn-notify-apply")
                    yield Button("📡 Check-ins (Dead-Man's Switch)…", id="btn-notify-checkin")
                yield TextArea("", id="notify-info", read_only=True)

            with LazyPane(id="view-logs", classes="view-pane"):
                with Horizontal(classes="toolbar"):
                    yield Select(
                        [("All Rclone & Backup Services", "ALL")],
                        value="ALL",
                        allow_blank=False,
                        id="log-unit-select",
                    )
                    yield Checkbox("Tail sync-*.log", value=True, id="chk-tail-file", classes="inline-chk")
                    yield Checkbox("Select & Copy Mode", value=False, id="chk-select-mode", classes="inline-chk")
                    yield Button("Copy Selection", variant="success", id="btn-copy-selected")
                    yield Button("Copy Errors", variant="error", id="btn-copy-errors")
                    yield Button("Copy Last 50", variant="primary", id="btn-copy-recent")
                    yield Button("Pause Stream", variant="warning", id="btn-toggle-stream")
                    yield Button("Clear", id="btn-clear-logs")
                    yield Button("📄 Skipped Files", id="btn-skipped-reports")
                yield RichLog(id="log-viewer", highlight=False, markup=True, wrap=True, max_lines=2500)
                yield TextArea("", read_only=True, show_line_numbers=True, id="log-selectable", classes="hidden")

        yield Static("Ready.", id="status-bar")
        yield Footer()

    def on_mount(self) -> None:
        # your own plugins: only for this screen app (never the background services — the uptime monitor, the 📮
        # outbox — which must not depend on code you added), and only the files you approved, exactly as approved
        if not DEMO and not SELF_TEST and "PYTEST_CURRENT_TEST" not in os.environ:
            if CENTRAL_CMD.is_symlink() or CENTRAL_CMD.exists():
                write_central_launcher()     # (an older install's link to the script: the quicker launcher now)
            probs = load_local_plugins(self.state)
            self.refresh_addon_menu()
            if probs:
                self.set_timer(2.0, lambda: self.notify("\n".join(probs) + "\n(🧩 Plugins › 🧩 Your Own Plugins)",
                                                        title="Plugins not loaded", severity="warning", timeout=15))
        self.bm_session = session_info()
        if self.bm_session["remote"]:
            # The terminal window / tab title says it too.
            self.title = f"Backup Manager — REMOTE: {self.bm_session['host']}"
            self.sub_title = session_summary(self.bm_session)
        self.module_row_menus = getattr(self, "module_row_menus", {})
        self.module_row_menus["disks-table"] = self._disk_row_menu
        self.module_row_menus["prog-table"] = self._prog_row_menu
        self.module_row_menus["mods-table"] = self._mods_row_menu   # (a plugin: install / turn on / off / remove it)
        self.module_row_menus["addon-table"] = self._addon_row_menu   # (an add-on page's row: what the add-on offers)
        self.module_row_menus["fw-table"] = lambda: self._fw_row_menu() if self._ns_offer("firewall") else []
        self.module_row_menus["sshc-table"] = self._sshc_row_menu
        self.module_row_menus["ssh-hosts-table"] = self._ssh_hosts_row_menu
        self.module_row_menus["ssh-keys-table"] = self._ssh_keys_row_menu
        self.module_row_menus["scp-table"] = self._scp_row_menu
        self.module_row_menus["rec-table"] = self._rec_row_menu
        self.module_row_menus["act-table"] = self._act_row_menu
        self.module_row_menus["fh-table"] = self._fh_row_menu
        self._fh_settings_sync()
        self.set_timer(3, self._alerts_scripts_update)   # after the move to named Discord channels (once)
        self.module_row_menus["doctor-table"] = self._doctor_row_menu
        self.module_row_menus["fleet-table"] = self._fleet_row_menu
        self.module_row_menus["ff-table"] = self._ff_row_menu
        self.module_row_menus["ex-table"] = self._ex_row_menu
        self.module_row_menus["rec-missing"] = self._rec_missing_menu
        self.module_row_menus["ransom-table"] = self._ransom_row_menu
        self.module_row_menus["sec-table"] = self._sec_row_menu
        self.module_row_menus["hub-table"] = self._hub_row_menu
        self.module_row_menus["up-table"] = lambda: self._up_row_menu() if "uptime" in NS_LOADED else []
        self.module_row_menus["vm-table"] = self._vm_row_menu
        self.module_row_menus["dr-table"] = lambda: self._dr_row_menu() if "vmlab" in NS_LOADED else []
        self.module_row_menus["restic-repos-table"] = self._repos_row_menu
        self.module_row_menus["dh-disks"] = self._dh_disk_menu
        self.module_row_menus["zfs-pools-table"] = self._zpool_row_menu
        self.module_row_menus["zfs-datasets-table"] = self._zds_row_menu
        self.module_row_menus["btrfs-fs-table"] = self._bfs_row_menu
        self.module_row_menus["btrfs-subvols-table"] = self._bsv_row_menu
        self.module_row_menus["srv-table"] = self._srv_row_menu
        self.module_row_menus["st-table"] = self._st_row_menu
        self.module_row_menus["health-table"] = lambda: self._health_row_menu() if "remotehealth" in NS_LOADED else []
        self.module_row_menus["wg-peers-table"] = lambda: self._wg_peer_row_menu() if "wireguard" in NS_LOADED else []
        self.module_row_menus["dh-scrubs"] = self._dh_scrub_menu
        rt = self.query_one("#remotes-table", DataTable)
        rt.add_columns("Remote Name", "Type", "Used In")
        rt.cursor_type = "row"

        mt = self.query_one("#mounts-table", DataTable)
        mt.add_columns("Service Unit", "Remote", "Mount Point", "VFS / Cache", "Health & Suggestions", "Status")
        mt.cursor_type = "row"

        st = self.query_one("#syncs-table", DataTable)
        st.add_columns("Job", "Tool", "Mode", "Path 1", "Path 2", "Runs", "Status", "Last Run",
                       ".sync Markers (1 · 2)")
        st.cursor_type = "row"

        ajt = self.query_one("#active-jobs-table", DataTable)
        ajt.add_columns("PID", "Source", "Destination", "Progress", "Speed", "ETA", "Elapsed", "Current Transfer")
        ajt.cursor_type = "row"

        rst = self.query_one("#restic-table", DataTable)
        rst.add_columns("Job", "Source", "Repository", "Schedule", "Keeps (days/weeks/months)", "Status / Progress",
                        "Health", "Size (growth)")
        rst.cursor_type = "row"

        zpt = self.query_one("#zfs-pools-table", DataTable)
        zpt.add_columns("Pool", "Size", "Allocated", "Free", "Health")
        zpt.cursor_type = "row"

        zdt = self.query_one("#zfs-datasets-table", DataTable)
        zdt.add_columns("Name", "Type", "Used", "Avail", "Mountpoint", "Compression", "Record / Volblock")
        zdt.cursor_type = "row"

        bft = self.query_one("#btrfs-fs-table", DataTable)
        bft.add_columns("UUID", "Total", "Used", "Devices")
        bft.cursor_type = "row"

        bst = self.query_one("#btrfs-subvols-table", DataTable)
        bst.add_columns("ID", "Parent ID", "Path", "Mountpoint", "Root Mount")
        bst.cursor_type = "row"

        self._setup_extra_tables()
        self.call_after_refresh(self._compact_toolbars)
        self.set_interval(3.0, self._home_running_tick)
        self.set_interval(4.0, self._tasks_badge)
        self.set_interval(60.0, lambda: self._home_health_refresh() if getattr(self, "current_view", "") == "view-home" else None)
        self.call_after_refresh(self._home_health_refresh)
        self.set_timer(1.5, self._firstrun_maybe_offer)
        self.set_interval(2.0, self._restic_live_tick)
        self.set_interval(2.0, self._engine_live_tick)
        self.set_timer(3.0, self._br_conf_startup_check)
        self.set_timer(5.0, self._cfgbak_orphan_check)
        self.set_interval(30.0, self._br_secret_copy_tick)     # (the nightly config backup's copy of root's plan files)
        self.call_after_refresh(self._modules_startup)
        self.call_after_refresh(self._plugins_startup)
        if not DEMO and not SELF_TEST and "PYTEST_CURRENT_TEST" not in os.environ:   # (leftovers never fill a disk: in the background)
            self.run_worker(tidy_leftovers, thread=True, group="tidy", exclusive=True)
        if not SELF_TEST:   # (empties what's past its keeping time)
            self.call_after_refresh(self._trash_startup)
        self.call_after_refresh(self._fh_startup)
        self.call_after_refresh(self._home_running_tick)
        self._setup_ssh_tables()

        summary = scan_existing_services(self.state)
        stale_report = scan_stale_and_conflicting_mounts(self.state)
        sys_units = stale_report["conflicting_system_units"]
        issues = stale_report["issues"]

        if self.state.get("auto_fix_stale_mounts", True) and issues and not sys_units and not SELF_TEST:   # (it unmounts and restarts units)
            auto = [i for i in issues if i.get("auto", True)]
            self._execute_stale_mount_fix({**stale_report, "issues": auto}, quiet_startup=True, left=len(issues) - len(auto))
        else:
            self.refresh_all()
            self.refresh_active_jobs_table()
            self.restart_log_stream()
            if sys_units or issues:
                def handle_startup_stale(action: str | None) -> None:
                    if action == "fix":
                        self._execute_stale_mount_fix(stale_report)

                self.push_screen(StaleMountsModal(stale_report), handle_startup_stale)
                self.set_status(
                    f"⚠️ Found {len(issues)} stale mount(s) & {len(sys_units)} conflicting system unit(s)."
                )
            else:
                self.set_status(
                    f"Ready — {summary['total_mounts']} mount(s), {summary['total_syncs']} sync(s) & {len(self.state.get('restic_jobs', []))} Restic job(s)."
                )

        self.set_interval(2.0, self._tick_active_jobs)
        self.set_interval(2.0, self._say_fh_failed)      # (a safety copy that couldn't be kept: said, never quiet)
        # 1) One startup scan: can this machine run the TUI and its generated scripts at all?
        # 2) Then the per-utility scan for the view we open on (repeated on every view switch).
        self._focus_view_table("view-home")
        # Startup + per-page dependency scans feed the top-bar indicator (no pop-ups).
        self.update_dependency_indicator("view-home")
        self.set_interval(0.6, self._flash_dependency_indicator)
        self.set_interval(0.25, self._flush_log_entries)
        self._start_freeze_watchdog()
        if not SELF_TEST:
            self._startup_sync_and_mount_fixes()
        if not all_jobs(self.state):
            # (no backups yet: the first thing to do has the focus — Enter starts it, no Tab needed)
            self.set_timer(0.5, self._focus_firstrun)
        if not DEMO and not SELF_TEST:   # (the retired AI assistant: its key and settings removed once, said once)
            with contextlib.suppress(Exception):
                _chg, _note = retire_ai_assistant(self.state)
                if _chg:
                    save_state(self.state)
                    log_activity("Retired", "AI assistant: its settings (and key file, if any) removed")
                if _note:
                    self.set_timer(3.0, lambda: self._result("🤖 AI assistant retired", True, _note))
        self.set_timer(2.5, self._settings_format_check)
        self.set_timer(4.0, self._emptied_look)
        if not DEMO:
            self.set_timer(1.5, self._say_damaged_settings)
        if not DEMO:
            _pi = platform_issue()
            if _pi:   # (no systemd / an image-based system: said once at start, and in the Doctor)
                self.set_timer(1.0, lambda: self.notify(_pi[1], title="⚠️ This system", severity="warning",
                                                         timeout=25))
        self._setup_themes()
        if not SELF_TEST:   # (package managers, GitHub, and the time of the check saved)
            self._maybe_auto_check_updates()
        self._watch_script_file()
        self.set_interval(30, self._watch_script_file)
        if not SELF_TEST:
            self._maybe_auto_check_tools()

    def _say_damaged_settings(self) -> None:
        """A settings file that couldn't be read and was put aside: said once, and never over a window you're using. (It was only said on
        stderr, under the app's own screen. The Setup Doctor keeps it on its list.)"""
        with contextlib.suppress(OSError):
            mark = CONFIG_DIR / ".damaged-said"
            said = mark.read_text().split("\n") if mark.exists() else []
            bad = [f.name for f in sorted(CONFIG_DIR.glob("state.corrupt-*.json")) if f.name not in said]
            if not bad:
                return
            if len(self.screen_stack) > 1:
                self.set_timer(5, self._say_damaged_settings)
                return
            if not SELF_TEST:   # (said again by the real app)
                mark.write_text("\n".join((said + bad)[-50:]))
            self._result("⚠️ Your settings file was damaged", False, f"It couldn't be read and was put aside as {bad[-1]}, so jobs may be missing "
                         "here. They still run from their own scripts, but alerts may be off.\n\nRestore your newest config backup: 🛟 Backups › "
                         "Config Backup › ♻️ Restore. Don't make the jobs again by hand before that.")

    def _tick_active_jobs(self) -> None:
        # The /proc walk + per-job RC HTTP calls block the UI; only do it when visible.
        if self.current_view == "view-syncs":
            try:      # the timer can fire while the app is closing (its widgets already gone)
                self.refresh_active_jobs_table()
                self._refresh_last_run_column()
            except NoMatches:
                pass

    def _refresh_last_run_column(self) -> None:
        """Cheap (one small file per job): keeps 'Last Run' current even for runs shorter than a tick."""
        st = self.query_one("#syncs-table", DataTable)
        jobs = self.state.get("syncs", [])
        if st.row_count != len(jobs):
            return
        # (by its name: a column added before it made this write over Status)
        col = next((i for i, c in enumerate(st.ordered_columns) if str(c.label) == "Last Run"), None)
        if col is None:
            return
        for row, j in enumerate(jobs):
            try:
                st.update_cell_at(Coordinate(row, col), sync_last_run(j))
            except Exception:
                return

    def _switch_to_view(self, view_id: str) -> None:
        if view_id.startswith("addon:"):     # (an add-on from the menu: its page or its actions)
            self._addon_open(view_id[6:])
            return
        if view_id == "view-toolupdates":      # (a ⭐ from before the two pages became one)
            view_id = "view-syscheck"
        if view_id not in VIEW_TO_CATEGORY:
            return
        if view_id in HIDDEN_VIEWS and view_id in PLUGIN_OF_VIEW:
            pid = PLUGIN_OF_VIEW[view_id]
            self._confirm(f"🧩 {PLUGINS[pid]['title']} is off",
                          "That page belongs to a plugin that isn't turned on. Turn it on? (It only adds its pages — "
                          "the programs it uses are installed only if you ask on its page.)", "Turn On",
                          lambda: self._plugin_on(pid, then_open=view_id), "primary")
            return
        self.current_view = view_id
        self._build_view(view_id)
        if PLUGINS.get(PLUGIN_OF_VIEW.get(view_id, ""), {}).get("module"):
            self._ns_page_ready(view_id)     # module page: its own widgets, or the "install the module" note
        self.query_one("#content-switcher", ContentSwitcher).current = view_id

        self.query_one("#nav-location", Label).update(nav_location(self._menu_view(view_id), getattr(self, "nav_cat", None)))
        self._fav_button_refresh(view_id)

        if view_id == "view-zfs":
            self.refresh_zfs_tables()
        elif view_id == "view-btrfs":
            self.refresh_btrfs_tables()
        elif view_id == "view-syncs":
            self.refresh_active_jobs_table()
        self._on_extra_view_opened(view_id)
        self._module_view_opened(view_id)

        # After the dropdown closes it re-focuses itself, so move focus once that has happened.
        self.call_after_refresh(self._focus_view_table, view_id)
        # Re-scan on every visit (tools may have been installed/removed meanwhile).
        self.check_utility_dependencies(view_id, silent_if_ok=True)

    def set_status(self, msg: str) -> None:
        self.query_one("#status-bar", Static).update(safe_markup(msg))

    def notify(self, message, *args, **kwargs):   # (toasts: names and paths in them show as typed)
        if kwargs.get("markup", True) and isinstance(message, str):
            message = safe_markup(message)
        return super().notify(message, *args, **kwargs)   # (a toast's title is plain text in Textual: left as is)

    def _copy_text_with_feedback(self, text: str, label: str) -> None:
        if not text.strip():
            self.set_status(f"Nothing to copy for {label}.")
            return
        self.copy_to_clipboard(text)
        backend, verified = write_system_clipboard(text)
        line_count = len(text.splitlines())
        msg, severity = clipboard_result_message(f"{label} ({line_count} line(s))", backend, verified)
        self.set_status(msg)
        if not verified:
            self.notify(msg.replace("🖥️ Show in Terminal", "Select & Copy Mode"), severity=severity, timeout=12)

    LOG_FLUSH_MAX_LINES = 300
    LOG_FIRST_MAX_LINES = 1000     # drawn at once when the log page is opened
    _log_waited = False

    def _append_log_entry(self, plain_line: str, formatted_markup: str) -> None:
        # Lines are queued and drawn in batches by _flush_log_entries. Writing each line straight
        # into the RichLog froze the UI when a finished sync appended thousands of lines at once.
        self.raw_log_buffer.append(plain_line)
        self._log_pending.append(formatted_markup)

    def _flush_log_entries(self) -> None:
        if not self._log_pending:
            return
        try:
            viewer = self.query_one("#log-viewer", RichLog)
            shown = viewer.is_attached and viewer.size.width > 0
        except (NoMatches, IndexError):   # a dialog in front: the log isn't on the active screen
            shown = False
        if not shown:   # (a RichLog that was never shown keeps every line, and draws them all when it's opened)
            self._log_waited = True
            del self._log_pending[:-(self.LOG_FIRST_MAX_LINES + 1)]     # (one more than is drawn: "some were skipped")
            return
        limit = self.LOG_FIRST_MAX_LINES if self._log_waited else self.LOG_FLUSH_MAX_LINES
        self._log_waited = False
        pending, self._log_pending = self._log_pending, []
        if len(pending) > limit:
            pending = pending[-limit:]
            pending.insert(0, "[dim]… earlier lines skipped here "
                              "(the last 2,500 lines are kept for Copy / Select mode) …[/dim]")
        viewer.write("\n".join(pending))

    def _sync_selectable_log_view(self) -> None:
        ta = self.query_one("#log-selectable", TextArea)
        ta.load_text("\n".join(self.raw_log_buffer))
        ta.scroll_end(animate=False)

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "home-health":      # (a backup on the home page: why it has its mark)
            rows = getattr(self, "home_rows", None) or []
            if 0 <= event.cursor_row < len(rows):
                self._home_health_why(rows[event.cursor_row])
            return
        try:
            row_vals = event.data_table.get_row(event.row_key)
            row_text = " | ".join(str(v) for v in row_vals)
        except Exception:
            row_vals, row_text = [], ""
        pane = next((a for a in event.data_table.ancestors if "view-pane" in getattr(a, "classes", ())), None)
        if pane is not None and (pane.id in getattr(self, "action_menus", {}) or
                                 event.data_table.id in getattr(self, "module_row_menus", {})):
            # the menu's title names the item: the first cell with words in it (a status mark like ✅ isn't a name)
            names = (re.sub(r"^[^\w/~.(\[]+", "", re.sub(r"\s+", " ", str(v))).strip() for v in row_vals)
            first = next((n for n in names if n), "this row")
            self._open_actions_menu(pane.id, title=f"≡ {first[:60]}", extra=[("📋 Copy this row", "__copyrow__")],
                                    row_text=row_text, table_id=event.data_table.id or "")
            return
        if row_text:
            self._copy_text_with_feedback(row_text, "selected table row")

    def _deps_for_view(self, view_id: str) -> list[str]:
        deps = list(VIEW_TO_DEPS.get(view_id, []))
        if view_id == "view-cfgbak" and any(d["source"] != LOCAL_SOURCE for j in self.state.get("cfgbak_jobs", [])
                                            for d in j.get("dests", [])):
            deps.append("rclone")
        if view_id == "view-logs" and graphical_session():
            deps.append("clipboard")  # the copy buttons; over SSH no clipboard tool could help
        if view_id in ("view-syncs", "view-settings", "view-rsync"):
            if any(j.get("tool") == "rsync" for j in self.state.get("syncs", [])) or view_id == "view-rsync":
                deps += ["rsync", "ssh"]
            trig = {j.get("trigger") for j in self.state.get("syncs", [])}
            if "realtime" in trig:
                deps.append("inotifywait")
            if any(sync_on_cron(j) for j in self.state.get("syncs", [])):
                deps.append("cron")
            if "cron-root" in trig:
                deps.append("sudo")
        if not discord_channels(self.state):
            deps = [d for d in deps if d != "curl"]  # only used for Discord notifications
        if view_id == "view-restic":
            # A restic repo on an rclone remote or sftp needs those tools too.
            for rj in self.state.get("restic_jobs", []):
                for r in restic_repos(rj):
                    repo = r.get("repo", "")
                    if repo.startswith("rclone:") and "rclone" not in deps:
                        deps.append("rclone")
                    if repo.startswith("sftp:") and "ssh" not in deps:
                        deps.append("ssh")
        engine = next((e for e, cfg in BACKUP_ENGINES.items() if cfg["view"] == view_id), None)
        if engine:
            for j in self.state.get("backup_jobs", []):
                if j.get("engine") != engine:
                    continue
                for r in restic_repos(j):
                    repo = r.get("repo", "")
                    if repo.startswith("rclone:") or is_rclone_remote(repo):
                        deps.append("rclone")
                    if repo.startswith("ssh://"):
                        deps.append("ssh")
                if engine == "tar":
                    comp_dep = TAR_COMPRESSION.get(j.get("compression", "zstd"), (None, None, None))[2]
                    if comp_dep:
                        deps.append(comp_dep)
                    if j.get("encrypt"):
                        deps.append("gpg")
            if discord_channels(self.state):
                deps.append("curl")
        if view_id == "view-clonezilla" and any(is_rclone_remote(l) for l in self.state.get("clonezilla_locations", [])):
            deps += ["rclone", "fuse"]
        return list(dict.fromkeys(deps))

    def check_utility_dependencies(
        self,
        view_id: str | None = None,
        silent_if_ok: bool = False,
        all_deps: bool = False,
        startup: bool = False,
        force_prompt: bool = False,
        dep_ids_override: list[str] | None = None,
        label_override: str = "",
    ) -> bool:
        """Scan dependencies. Returns True when every required binary is present.

        Automatic checks (page switches, startup, after saving a job) never open a dialog —
        they only update the flashing indicator button in the top bar. A dialog opens only when
        the user asks (indicator / "Scan All Dependencies") or presses a button that can't work
        without a missing tool (force_prompt).
        """
        if silent_if_ok and not force_prompt and dep_ids_override is None and not all_deps:
            report = self.update_dependency_indicator()
            return not report["missing"]

        target_view = view_id or self.current_view
        if dep_ids_override is not None:
            dep_ids: list[str] | None = dep_ids_override
            context_label = label_override or "This action"
            env_problems: list[str] = []
        elif startup:
            dep_ids = STARTUP_DEPS
            context_label = "Startup (core requirements)"
            env_problems = check_runtime_environment(None)
        elif all_deps:
            dep_ids = None
            context_label = "All Utilities"
            env_problems = check_runtime_environment(None)
        else:
            report = self._dependency_report(target_view)
            self._open_dependency_modal(report["dep_ids"], report["label"], report["missing"],
                                        report["outdated"], report["env"])
            return not report["missing"]

        scan = scan_dependencies(dep_ids=dep_ids) if dep_ids != [] else []
        missing = [item for item in scan if not item["installed"]]
        outdated = [item for item in scan if item["installed"] and item["outdated"]]
        self._open_dependency_modal(dep_ids, context_label, missing, outdated, env_problems)
        return not missing

