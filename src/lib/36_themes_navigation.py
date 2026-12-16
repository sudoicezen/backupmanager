# --- THEMES ---
# Colour themes registered with Textual. The Windows 95/98 one also switches on extra styling
# (bevelled buttons, sunken fields, navy title bars) via the App class "-win95".
CUSTOM_THEMES: list[dict] = [
    {"name": "win95", "label": "Windows 95 / 98", "dark": False,
     "primary": "#000080", "secondary": "#808080", "accent": "#000080", "foreground": "#000000",
     "background": "#008080", "surface": "#c0c0c0", "panel": "#c0c0c0", "boost": "#dfdfdf",
     "success": "#008000", "warning": "#808000", "error": "#800000",
     "variables": {"footer-background": "#c0c0c0", "footer-foreground": "#000000",
                   "footer-key-foreground": "#000080", "footer-description-foreground": "#000000",
                   "block-cursor-background": "#000080", "block-cursor-foreground": "#ffffff",
                   "input-selection-background": "#000080 60%", "scrollbar": "#808080",
                   "scrollbar-background": "#dfdfdf"}},
    {"name": "dos-blue", "label": "DOS / Norton Commander", "dark": True,
     "primary": "#00aaaa", "secondary": "#aaaaaa", "accent": "#ffff55", "foreground": "#ffffff",
     "background": "#0000aa", "surface": "#0000aa", "panel": "#000080", "boost": "#0000cc",
     "success": "#55ff55", "warning": "#ffff55", "error": "#ff5555",
     "variables": {"block-cursor-background": "#00aaaa", "block-cursor-foreground": "#000000",
                   "footer-background": "#00aaaa", "footer-foreground": "#000000",
                   "footer-key-foreground": "#ffffff"}},
    {"name": "amber", "label": "Amber Terminal", "dark": True,
     "primary": "#ffb000", "secondary": "#cc8c00", "accent": "#ffcc33", "foreground": "#ffb000",
     "background": "#000000", "surface": "#0d0900", "panel": "#1a1200", "boost": "#261a00",
     "success": "#ffb000", "warning": "#ffcc33", "error": "#ff6600"},
    {"name": "phosphor", "label": "Green Phosphor", "dark": True,
     "primary": "#33ff33", "secondary": "#22aa22", "accent": "#66ff66", "foreground": "#33ff33",
     "background": "#000000", "surface": "#001a00", "panel": "#002600", "boost": "#003300",
     "success": "#33ff33", "warning": "#ccff33", "error": "#ff5533"},
]
CUSTOM_THEME_NAMES = {t["name"] for t in CUSTOM_THEMES}
# Textual's own themes worth offering (only those present in the installed Textual are shown).
BUILTIN_THEME_LABELS: list[tuple[str, str]] = [
    ("textual-dark", "Default (dark)"),
    ("textual-light", "Default (light)"),
    ("nord", "Nord"),
    ("dracula", "Dracula"),
    ("gruvbox", "Gruvbox"),
    ("tokyo-night", "Tokyo Night"),
    ("catppuccin-mocha", "Catppuccin Mocha"),
    ("monokai", "Monokai"),
    ("solarized-light", "Solarized Light"),
]


def make_custom_themes() -> list:
    if Theme is None:
        return []
    out = []
    for t in CUSTOM_THEMES:
        kwargs = {k: v for k, v in t.items() if k not in ("label",)}
        try:
            out.append(Theme(**kwargs))
        except TypeError:
            kwargs.pop("variables", None)
            kwargs.pop("boost", None)
            out.append(Theme(**kwargs))
    return out


class ThemeItem(Button):
    """A theme in the picker; hovering or moving onto it previews the theme."""

    def __init__(self, label: str, name: str, current: bool):
        super().__init__(("● " if current else "  ") + label, classes="nav-tool theme-item")
        self.theme_name = name

    def on_enter(self, event: events.Enter) -> None:
        self.screen.preview(self.theme_name)

    def on_focus(self, event: events.Focus) -> None:
        self.screen.preview(self.theme_name)


class ThemePickerModal(ModalScreen[str | None]):
    """Pick a theme with live preview; Esc puts the old one back."""

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("down", "app.focus_next", "Next", show=False),
        Binding("up", "app.focus_previous", "Previous", show=False),
    ]

    def __init__(self, choices: list[tuple[str, str]], current: str):
        super().__init__()
        self.choices = choices
        self.original = current

    def compose(self) -> ComposeResult:
        with Container(id="modal-box"):
            yield Label("🎨 Choose a Theme", classes="modal-title")
            yield Label("Move over a theme to preview it · Enter or click to keep it · Esc to cancel.",
                        classes="hint")
            with Vertical(id="theme-list"):
                for name, label in self.choices:
                    yield ThemeItem(label, name, name == self.original)

    def on_mount(self) -> None:
        cur = next((b for b in self.query(ThemeItem) if b.theme_name == self.original), None)
        if cur:
            cur.focus()

    def preview(self, name: str) -> None:
        self.app.bm_apply_theme(name, save=False)

    def action_cancel(self) -> None:
        self.app.bm_apply_theme(self.original, save=False)
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if isinstance(event.button, ThemeItem):
            self.dismiss(event.button.theme_name)


class NavCategoryItem(Button):
    """A category in the main menu: choosing it opens the list of its utilities."""

    def __init__(self, label: str, cat_id: str, current: bool):
        n = len(CATEGORY_UTILITIES.get(cat_id, []))
        text = f"{label}" if n == 1 else f"{label}  ›"
        super().__init__(("● " if current else "  ") + text, id=f"navcat-{cat_id}", classes="nav-cat")
        self.cat_id = cat_id


class NavToolItem(Button):
    """A utility in a category's list; choosing it opens that page."""

    def __init__(self, label: str, view_id: str, cat_id: str, current: bool, fav: bool = False):
        self.base_label = label
        super().__init__(("● " if current else "  ") + label + ("  ★" if fav else ""), classes="nav-tool")
        self.view_id = view_id
        self.cat_id = cat_id


class NavBackItem(Button):
    """'‹ Back' at the top of a category's list: returns to the main menu."""

    def __init__(self, cat_id: str):
        super().__init__("‹ Back to Main Menu", classes="nav-back")
        self.cat_id = cat_id


class NavMenuModal(ModalScreen[str | None]):
    """The main menu in two levels: the categories, and — after choosing one — that category's utilities
    with a Back button. Returns "category-id|view-id" (a page can sit in more than one category)."""

    BINDINGS = [
        Binding("escape", "back", "Back / Close"),
        Binding("down", "app.focus_next", "Next", show=False),
        Binding("up", "app.focus_previous", "Previous", show=False),
        Binding("right", "enter_cat", "Open", show=False),
        Binding("left", "back", "Back", show=False),
        Binding("backspace", "back", "Back", show=False),
        Binding("asterisk", "fav", "★ Favorite", show=False),
        Binding("f", "fav", "★ Favorite", show=False),
    ]

    def __init__(self, current_view: str, current_cat: str | None = None):
        super().__init__()
        self.current_view = current_view
        cat = current_cat if current_cat and any(v == current_view for _, v in CATEGORY_UTILITIES.get(current_cat, [])) \
            else VIEW_TO_CATEGORY.get(current_view, MENU_CATEGORIES[0][1])
        self.current_cat = cat
        self.open_cat: str | None = None

    def compose(self) -> ComposeResult:
        utils = {c: [(lbl, v) for lbl, v in CATEGORY_UTILITIES[c] if v not in HIDDEN_VIEWS] for _l, c in MENU_CATEGORIES}
        cats = [(lbl, c) for lbl, c in MENU_CATEGORIES if utils[c]]
        favs = [v for v in (getattr(self.app, "state", {}) or {}).get("favorites", []) if v not in HIDDEN_VIEWS]
        self.favs = set(favs)
        fav_items = []
        for v in favs:
            for cl, c in cats:
                lbl = next((l for l, vv in utils[c] if vv == v), None)
                if lbl:
                    fav_items.append((short_tool_label(cl, lbl) if c != "cat-home" else lbl, v, c))
                    break
        # Wide enough for the longest entry, so nothing gets cut off.
        longest = max([len(lbl) + 6 for lbl, _ in cats] + [26] +
                      [len(short_tool_label(cl, lbl)) + 7 for cl, c in cats for lbl, _ in utils[c]])
        with VerticalScroll(id="nav-menu-box") as box:
            box.styles.width = longest + 4
            with Vertical(id="nav-main", classes="nav-level"):
                yield Label("Main Menu", classes="nav-title")
                yield NavCategoryItem(f"⭐ Favorites ({len(fav_items)})", "cat-fav", False)
                for cat_label, cat_id in cats:
                    yield NavCategoryItem(cat_label, cat_id, cat_id == self.current_cat)
            with Vertical(id="navtools-cat-fav", classes="nav-level hidden"):
                yield NavBackItem("cat-fav")
                yield Label("⭐ Favorites", classes="nav-title")
                for label, view_id, cat_id in fav_items:
                    yield NavToolItem(label, view_id, cat_id, view_id == self.current_view, True)
                yield Label("[dim]Add one: press * (or f) on any utility in this menu, or click ☆ at the top of a "
                            "page. Press * again to remove it.[/dim]", classes="nav-hint")
            for cat_label, cat_id in cats:
                with Vertical(id=f"navtools-{cat_id}", classes="nav-level hidden"):
                    yield NavBackItem(cat_id)
                    yield Label(cat_label, classes="nav-title")
                    heads, last = MENU_GROUPS.get(cat_id, {}), None
                    for label, view_id in utils[cat_id]:
                        if heads.get(view_id) and heads[view_id] != last:
                            last = heads[view_id]
                            yield Label(f"[b]{last}[/b]", classes="nav-group")
                        yield NavToolItem(short_tool_label(cat_label, label), view_id, cat_id,
                                          view_id == self.current_view and cat_id == self.current_cat,
                                          view_id in self.favs)

    def on_mount(self) -> None:
        self.show_main(self.current_cat)

    def show_main(self, focus_cat: str | None = None) -> None:
        self.open_cat = None
        for lvl in self.query(".nav-level"):
            lvl.set_class(lvl.id != "nav-main", "hidden")
        # (a category may have gone — 🧩 Add-ons with its last add-on turned off: the first one, then)
        target = next(iter(self.query(f"#navcat-{focus_cat}")), None) if focus_cat else None
        (target or self.query(NavCategoryItem).first()).focus()

    def show_cat(self, cat_id: str) -> None:
        tools = CATEGORY_UTILITIES.get(cat_id, [])
        if len(tools) == 1:  # nothing to choose between: open it straight away
            self.dismiss(f"{cat_id}|{tools[0][1]}")
            return
        self.open_cat = cat_id
        for lvl in self.query(".nav-level"):
            lvl.set_class(lvl.id != f"navtools-{cat_id}", "hidden")
        group = self.query_one(f"#navtools-{cat_id}")
        items = list(group.query(NavToolItem))
        cur = next((b for b in items if b.view_id == self.current_view and cat_id == self.current_cat), None)
        (cur or (items[0] if items else group.query(NavBackItem).first())).focus()
        self.query_one("#nav-menu-box", VerticalScroll).scroll_home(animate=False)

    def action_enter_cat(self) -> None:
        if isinstance(self.focused, NavCategoryItem):
            self.show_cat(self.focused.cat_id)

    def action_fav(self) -> None:
        """★ / ☆ the highlighted utility (it's listed under ⭐ Favorites at the top of the menu)."""
        b = self.focused
        if not isinstance(b, NavToolItem):
            self.app.notify("Highlight a utility (not a category) and press * to make it a favorite.", timeout=4)
            return
        now = self.app.toggle_favorite(b.view_id)
        for item in self.query(NavToolItem):
            if item.view_id == b.view_id:
                cur = str(item.label)[:2]
                item.label = cur + item.base_label + ("  ★" if now else "")
        try:
            self.query_one("#navcat-cat-fav", NavCategoryItem).label = \
                f"  ⭐ Favorites ({len([v for v in self.app.state.get('favorites', []) if v in VIEW_TO_CATEGORY])})  ›"
        except Exception:  # noqa: BLE001
            pass

    def action_back(self) -> None:
        if self.open_cat:
            self.show_main(self.open_cat)
        else:
            self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        b = event.button
        if isinstance(b, NavToolItem):
            self.dismiss(f"{b.cat_id}|{b.view_id}")
        elif isinstance(b, NavCategoryItem):
            self.show_cat(b.cat_id)
        elif isinstance(b, NavBackItem):
            self.show_main(b.cat_id)

    def on_click(self, event: events.Click) -> None:
        # A click on the dimmed background (outside the menu) closes it.
        try:
            widget, _ = self.get_widget_at(event.screen_x, event.screen_y)
        except Exception:
            return
        if widget is self:
            self.dismiss(None)


ACTION_GROUPS: list[tuple[str, str]] = [
    ("add", "Add"), ("run", "Run"), ("view", "View"), ("change", "Change"), ("maint", "Maintenance"),
    ("remove", "Remove"), ("more", "Other"),
]


def action_group(label: str) -> str:
    """Which Actions-menu group a toolbar button belongs in, from its label."""
    t = re.sub(r"\s+", " ", label).strip()
    low = t.lower()
    if re.match(r"^(- |🗑|⏏|🧨|⏹)", t) or re.search(r"\b(remove|delete|destroy|purge|wipe|unmount|stop|forget)\b", low):
        return "remove"
    if re.match(r"^(📜|📄|📊|🩺|🔄|ℹ️|🔍|🔎|🔗)", t) or re.search(r"\b(inspect|audit|rescan|refresh)\b", low):
        return "view"
    if re.match(r"^(⏯|✏️|🔑|🧭|🙋|🔐|🛡️|🔓)", t):
        return "change"
    if re.match(r"^(\+|➕|📥|🧩)", t) or re.search(r"\b(add|new|create|import|deploy|setup|set up|launch)\b", low):
        return "add"
    if re.match(r"^(▶|💾|🧪|🔁)", t) or re.search(r"\b(run|backup now|back up|start|mount|sync|test|dry|up|"
                                                r"clone|send|connect|open)\b", low):
        return "run"
    if re.match(r"^(📂|👀)", t) or re.search(
            r"\b(view|show|status|snapshots|log|logs|details|find|browse|preview|usage|list|check)\b", low):
        return "view"
    if re.match(r"^(🧹|♻️|✨)", t) or re.search(r"\b(prune|repair|update|install|format|partition|restore|rotate|"
                                                r"rebuild|fix|clean|apply)\b", low):
        return "maint"
    if re.match(r"^(⚙️|🗂️)", t) or re.search(
            r"\b(edit|toggle|timer|settings|rename|password|key|destinations|tune|routing|enable|disable|preset|"
            r"boot|markers|options|permissions|harden|undo)\b", low):
        return "change"
    return "more"


class ActionMenuModal(ModalScreen[str | None]):
    """A simple list of choices — a page's other actions as a drop-down under its ≡ Actions button, or a list of
    jobs to pick from. Returns the chosen value (button id / job key)."""

    BINDINGS = [
        Binding("escape", "close", "Close"),
        Binding("down", "app.focus_next", "Next", show=False),
        Binding("up", "app.focus_previous", "Previous", show=False),
    ]

    def __init__(self, items: list[tuple[str, str]], anchor: tuple[int, int] | None = None, title: str = ""):
        """items: (label, value); anchor: (x, y) on screen to open at (centred when None)."""
        super().__init__()
        self.items = items
        self.open_at = anchor   # (not "anchor": that's a Textual widget method)
        self.title_text = title
        self.set_class(anchor is None, "-centred")

    def compose(self) -> ComposeResult:
        longest = max([len(l) for l, _v in self.items] + [len(x) for x in self.title_text.splitlines()] + [24])
        with VerticalScroll(id="act-menu-box") as box:
            box.styles.width = min(longest + 12, 120)
            box.styles.max_width = "100%"
            if self.open_at:
                box.styles.margin = (self.open_at[1], 0, 0,      # (never past the right edge)
                                     max(0, min(self.open_at[0], self.app.size.width - min(longest + 12, 120))))
            if self.title_text:
                yield Label(self.title_text, classes="act-heading")
            for lbl, val in self.items:
                b = Button(lbl, classes="nav-tool")
                b.target_id = val  # type: ignore[attr-defined]
                yield b

    def on_mount(self) -> None:
        btns = list(self.query(Button))
        if btns:
            btns[0].focus()

    def action_close(self) -> None:
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(getattr(event.button, "target_id", None))

    def on_click(self, event: events.Click) -> None:
        try:
            widget, _ = self.get_widget_at(event.screen_x, event.screen_y)
        except Exception:
            return
        if widget is self:
            self.dismiss(None)


