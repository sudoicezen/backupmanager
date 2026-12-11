# Writing a backupmanager add-on (a plugin of your own)

**Words:** in the app, **🧩 Add-ons** are these files, yours or official ones like Immich. Each one that's on gets its
own entry in the menu's 🧩 Add-ons section. **Plugins** are the app's built-in page groups (Restic, Docker…) you turn
on and off. Both are managed in 🧩 Plugins.

An add-on adds what this utility does for one more program or place — "back up Immich right", "dump this app's
database before each backup", "check that X is protected" — on top of the app's own building blocks. You (or your
LLM) can write one for your own computer. **Read `modules/plugin_immich.py` first: it's the worked example.**

## Where it goes, and how it's trusted

- A plugin is one Python file: `~/.config/backupmanager/plugins/<name>.py`.
- It **never loads by itself**. 🧩 Plugins › 🧩 Your Own Plugins shows it; you open it, read what it says it is
  (its `PLUGIN = {...}`, read without running it) and the whole file, and approve it with a typed "I agree".
- The approval is for **that exact file** (its SHA-256). Change one byte and it isn't loaded until you approve it
  again — so nothing can slip new code into a plugin you trusted.
- A file (or folder) anyone but you could change is refused.
- **An approved plugin can do anything you can.** It runs inside the app with your rights: your files, your
  network, your keys.
  - The app asks for sudo in the terminal and then remembers it for a few minutes. While sudo still remembers it, a
    plugin can also run root commands without anything being shown.
  - So approve only a plugin you've read, or one from someone you trust.
- Official plugins (in this repository's `modules/plugin_*.py`, maintained with the app — Immich is the first) are
  pinned by each version of the app, like the modules: they're rows of the 🧩 Plugins table and 🚀 Guided Setup,
  install without the approval step, and live in their own folder (`~/.config/backupmanager/official-plugins/`) — a
  plugin of yours never counts as an official one, whatever its file is called.

## The contract

```python
PLUGIN = {                      # plain values only (it's read without running the file)
    "id": "myapp",              # short, unique
    "title": "My App",          # shown in the menu
    "version": "1",
    "api": 1,                   # the contract version this file was written for
    "about": "One or two plain sentences: what it does for the user.",
}

def actions(app) -> list:       # what it can do: its menu entry, its page's "What It Can Do…", Ctrl+P
    return [("📸 Do the thing", lambda: do_the_thing(app))]

def page(app) -> dict:          # optional: its own page (🧩 Add-ons › <title>) — described, the app draws it
    return {
        "title": "📸 My App",
        "intro": "One or two plain sentences above the table.",
        "columns": ["What", "State", "Details"],
        "rows": [["My App", "✓ running", "v1.2"], ["Last backup", "⚠️ 3 days ago", ""]],
        "row_actions": lambda i: [("📸 Do the thing", lambda: do_the_thing(app))],   # Enter on row i
        "actions": actions(app),                                                     # optional: the page's button
    }

def doctor_rows(state) -> list: # optional: rows for 🩺 Setup Doctor
    return [{"sev": "⚠️", "job": "My App", "problem": "what's wrong, plainly",
             "fix": "where to fix it", "kind": "all", "ref": {}, "action": ""}]

def contributes(app, where) -> list:   # optional: entries in OTHER pages' menus
    if where["view"] == "view-docker" and where["place"] == "page":
        return [("🚀 Set up My App here", lambda: set_up(app))]
    if where["place"] == "row" and any("myapp" in c.lower() for c in where["cells"]):
        return [("📸 Protect this My App", lambda: protect(app))]
    return []
```

**About `contributes(app, where)`:**
- **It's asked each time a menu opens:** a page's ≡ Actions (the Docker and Podman pages: ☰ Actions), or a row's
  own menu (Enter on a row). Keep it quick: no commands, no files, no network. Do slow work inside the function
  you return.
- **`where` says which menu:**
  - `place`: "page" or "row";
  - `view`: the page, such as "view-docker", "view-restic" or "view-syncs" (every page:
    `bm.CATEGORY_UTILITIES`);
  - `table`: the table the row is in, such as "cm-docker-st" (compose stacks), "cm-docker-ct" (containers;
    "cm-docker-im" images, "-vo" volumes, "-nw" networks; Podman: "cm-podman-…") or "restic-table";
  - `cells`: the row's text, one string per column;
  - `job` and `job_kind`: when the row is a backup job, a copy of it (changing it changes nothing) and its kind
    ("restic", "borg"…).
- **What you can add:** up to 8 entries per menu, each shown as "🧩 <your title>: <label>". You can only add entries
  to these menus, never change or hide the app's own buttons.
- **The safety rules:** an entry runs only while your add-on is on, and a mistake in it is caught and shown, never
  stopping the app.

**About `page(app)`:**
- **It runs in the background,** so it may run commands or read files. Don't touch the screen from it.
- **You describe the page, the app draws it** with its own table, buttons and look. Every value is shown exactly as
  written: text in `[brackets]` is never read as styling.
- **The 🔄 Refresh button** calls `page(app)` again.
- **Limits:** up to 12 columns and 2000 rows; a row with too few cells is filled with blanks.
- **Without `page`,** the add-on's menu entry opens its `actions` as a menu.
- **If `page` fails** (an error, or not a dict), the page is shown empty and says so. The error goes to 📜 Activity.

The loader gives the file a global **`bm`**: the app's own module. Everything below is reached through it
(`bm.shutil`, `bm.Path`, `bm._run_quiet(...)`). A plugin's mistakes are caught and logged (📜 Activity); they never
stop the app.

## Building blocks worth using (don't rebuild these)

| What | How |
|---|---|
| Run a command quietly (timeout, no crash) | `rc, out = bm._run_quiet([...], timeout=20)` |
| Show a message / text / result | `app.notify(...)`, `app._show_text(title, text)`, `app._result(title, ok, text)` |
| A form (inputs, selects, checkboxes, ❓ buttons) | `app.push_screen(bm.FormModal(title, fields, "OK", "primary", validate), done)` |
| A pick-one menu | `app._menu_fns(title, [(label, fn), …])` |
| Ask before something destructive | `app._confirm(title, text, "Do it", fn, "error")` (red = typed "I agree") |
| Root commands the user sees and confirms | `app._run_terminal_steps([["sudo", …]], "what this does")` |
| **Make a backup job, guided** (where, tool, schedule, password) | `app._firstrun_guide(preset={...})` — see below |
| Steps before each backup | job `pre_steps`: `{"type": "postgres"\|"mysql", "container", "folder", "user", "keep"}`, `{"type": "command", "command"}`, `{"type": "quiesce", "containers"}`, … |
| Settings (persisted) | `app.state` + `bm.save_state(app.state)` |
| A note in the activity log | `bm.log_activity("My App", "what happened")` (never a password) |

**The preset** — what a plugin usually wants: it decides *what* is backed up and *what runs first*; the user picks
where it goes, which tool, how often and the password in the first-backup guide they already know:

```python
app._firstrun_guide(preset={
    "title": "Immich", "name": "immich",                 # the job is called immich (immich-2, …)
    "sources": ["/srv/immich/library", "/home/alex/immich-db-dumps"],
    "note": "what's in it, in one sentence (shown on the 'where' step)",
    "pre_steps": [{"type": "postgres", "container": "immich_postgres", "folder": "/home/alex/immich-db-dumps",
                   "user": "postgres", "keep": 7, "label": "Immich's database"}],
})
```

## Rules the app keeps — keep them in your plugin

- **The user's data and secrets come first.** Never put a password, key or token on a command line (`ps` shows it to
  every user) or in the activity log; use files only you can read, or stdin/env.
- **Never change what the user didn't ask for**: firewall rules, other jobs, system files — warn, offer, and let them
  say yes.
- **Destructive = typed "I agree"** (`_confirm(..., "error")`), with what will be lost said plainly.
- **Guide, don't own**: what you set up should be plain scripts / units the user can read and run without the app.
- **Plain words** in everything the user reads: say what a thing does, not what it's like.
- **Check facts against the program's own docs**, and say in your plugin's `__doc__` which page you followed and
  that versions change (Immich's backup steps changed in 2.5).
