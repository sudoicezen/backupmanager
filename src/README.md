# src/ — backupmanager.py in readable pieces

`backupmanager.py` is built from these files, joined in the order listed in `PARTS`:

- `lib/` — everything that isn't a screen: paths and settings, each feature's logic, script and unit
  generators, dialogs (modals), help texts, demo mode, debug report, recovery rehearsal.
- `app/` — the main window, `BackupManagerApp`, split by page. These are methods of that one class, so
  they start indented; `app/00_app_core.py` holds the `class` line, the styles and the shared machinery.
- `main.py` — command-line flags and start-up.

```
python3 tools/build.py           # src/ → backupmanager.py
python3 tools/build.py --split   # backupmanager.py → src/
python3 tools/build.py --check   # do they match? (CI runs this)
```

Every piece shares one namespace, exactly as in the single file — there are no imports between them.
`PARTS` remembers each piece's first line with text in it, so `--split` knows where to cut; if you change
that first line, `build.py` tells you what to put in `PARTS`.
