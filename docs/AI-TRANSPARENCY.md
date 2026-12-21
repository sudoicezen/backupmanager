# AI transparency

Backup Manager was written by an AI, Claude, working with one maintainer who isn't a programmer. This page is here to
show that building with AI can work if you lay the groundwork first. It says honestly who brought which ideas, what
each of us got wrong, and how both changed the way the app is tested.

The decisions themselves, with their reasons, are in [DECISIONS.md](DECISIONS.md). The mistakes Claude keeps making,
and what it does instead, are in [MISTAKES.md](MISTAKES.md). Every number below was counted from those records, the
tests or the history.

## Who does what

- **Claude** writes the code, the tests and the documents, researches how each tool behaves, and proposes how to
  build things.
- **The maintainer** sets the direction, decides, and knows how backup tools *should* behave from years of helping
  people with them. They use the app on their own server like any user, and many of the worst bugs were found that
  way.
- Nothing is released without the maintainer's yes.

## The groundwork

None of this works by asking an AI for an app and trusting what comes back. What made it work:

- **Rules written down before the code.** What the app is for, what it must never do (lose data, leak a secret,
  change a firewall without asking), and how text should read. Claude reads them at the start of every session.
- **Research first.** Before a feature, Claude reads the tool's own documentation and tries it small. Anything not yet
  tried is marked as unverified.
- **Every decision written down with its reason,** so a later session doesn't undo it by accident.
- **Mistakes written down,** and turned into tests where a test can check them. An AI forgets between sessions. A test
  doesn't.
- **Tests as the guard, not trust.** Thousands of tests, on old and new tools, in a sandbox that can't touch a real
  computer.
- **A human who decides.** Claude proposes; nothing is released without the maintainer's yes.

## Ideas from the maintainer

What the maintainer asked for, and what it became.

- **Guide, don't own.** The app writes plain scripts and timers you can read and run without it. Remove the app, and
  your backups keep running.
- **Your data and secrets come first.** A risky action gets a warning, a safe default and a typed "I agree". It's
  never silently blocked: people stay in control.
- **Use what Linux already has.** Before building something, check whether a standard tool does it. This led to
  [LINUX_TOOLS.md](LINUX_TOOLS.md), and to combining tools instead of inventing new ones. For example, restic names
  each file by its checksum, so `sha256sum` can check a repository without the password.
- **A smaller core.** A feature freeze, a three-item home page, and everything outside backups, restores, syncs,
  snapshots and alerts moved into optional add-ons. Less code means less to keep safe.
- **Keep the settings in data files.** The maintainer asked why job settings lived inside the scripts' text. Moving
  them into plain files beside each script removed a whole class of quoting bugs, instead of fixing them one by one.
- **Tests catch bugs, not slow computers.** A test failed only because GitHub's computers were slower than ours. Since
  then, a time limit only guards against a test that hangs.
- **Test the old tools too.** Many people keep the rclone or restic their distro ships. GitHub now tests both the
  distro's older versions and the newest. That caught a real bug: scheduled syncs misread rclone 1.60's log.
- **A list of what we rely on in each tool.** The maintainer suggested keeping track of exactly what the app depends on
  in rclone, restic, Borg and Kopia, per version. That became [TOOL_CONTRACTS.md](TOOL_CONTRACTS.md), each line backed by
  a test.
- **A database of findings.** Every review finding is stored and searchable, so a fix starts by asking whether it was
  seen before.
- **"How can you be more reliable?"** After finding two bugs within minutes of an update, the maintainer asked Claude
  how it could find bugs in both the code and its own tests. The three checks below came from that question.
- **Test the checks like the app.** A check that has never been tested is only a promise. So the checks get tests
  of their own, and are sabotaged on purpose too.

## Ideas from Claude

What Claude proposed, and what it became.

- **Root jobs are sealed.** Anything that runs as root on a schedule never reads your home folder. Alerts from root
  go through an "outbox" that your own user delivers.
- **Rewrite instead of patching.** A settings format number: when it goes up, every job's files are written again by
  the new version, instead of being patched in place.
- **A fingerprint of every job file.** A test fails if a change alters what existing jobs get, unless that's said
  out loud.
- **Rules for fixing.** Two full reviews found 252 problems. 90 of them had been fixed before, in another place or
  only partly, and 26 were caused by an earlier fix. That led to rules: fix the cause everywhere at once, look back
  before patching, write down the reason with the fix. Claude proposed them and the maintainer agreed. They aren't the
  maintainer's own.
- **A page of repeated mistakes.** [MISTAKES.md](MISTAKES.md) is read before any change. A line leaves it only once
  a test makes that mistake impossible.
- **Tests behind a wall.** Every test runs where it can't reach the real computer, its network or its services.
- **A script that answers "can you run?"** Every backup script can now check itself (programs, passwords, folders)
  without backing anything up. The Doctor uses it.
- **The three checks:**
  - **The walk** opens every page and presses every button and window button, the way a person would.
  - **Sabotage** breaks the code in many small ways and lists each break no test notices.
  - **The shuffled run** runs the tests in a random order, to find tests that only pass because of an earlier one.
- **A weekly check that emails the maintainer.** During long breaks it runs every test, looks for newer tools, and
  opens one plain-words issue when something needs a look.

## How the ideas made the tests better

Each lesson, and the check that came out of it.

- **A bug a person found first.** The "📂 Browse" button in one window closed the app for about two weeks, until the
  maintainer pressed it. The test had opened the window but never pressed anything inside it. The walk now presses
  every button inside every window. Its first runs over every page found 4 more problems, crashes among them.
- **A check that was green but blind.** The walk first missed that same Browse bug: it skipped every "Back Up…"
  button, taking it for "Back". Since then, every new check must first find a bug planted on purpose.
- **Tests that missed broken code.** Sabotage of the code that lists what a job is made of: 16 of 53 breaks went
  unnoticed. After new tests, 6. Each of those 6 is explained.
- **Tests that depended on each other.** Shuffled runs found 6 tests that passed only because an earlier test had left
  something behind. Each was proven by planting the leftover on purpose, then fixed.
- **A check tested like the app.** The weekly GitHub check got 16 tests and was broken 22 ways on purpose: all 22 were
  caught. Doing this found 3 real faults in it. One would have hidden news of a newer tool in exactly the week it came
  out: its tests ran the script differently from how GitHub does.
- **A rule that was written but not followed.** A release went red on GitHub, and nobody looked. Now a push is
  refused until the last GitHub run is explained and the three checks have passed on that exact app file.

## Claude's mistakes

Claude makes mistakes, often the same kind more than once. A few, all in [MISTAKES.md](MISTAKES.md):

- Fixing one backup tool and forgetting the other three.
- Saying "✅" after a step that had failed.
- Telling the maintainer something was still to do when it had been built two days earlier. And proposing two
  safeguards that already existed. The rule now: check the code before proposing anything, not only before
  building it.
- Trusting a new check because it was green.

The answer each time is a rule, and wherever possible a test, so the next session doesn't depend on remembering.

## The maintainer's shortcomings

The maintainer asked for this section, to show both sides.

- **Not a programmer.** They can write a decent script, not much more, and can't check the code line by line. They
  rely on the tests, on Claude explaining a change in plain words, and on using the app themselves.
- **Not every Linux command.** They know how backup tools should behave, but not every command underneath or what
  the tools can do. Some early designs had to be redone once the research caught up.
- **No ground rules at the start.** Learning to work with AI took time: at first there was no structure, no list of
  decisions and no rule to research first. Those came after problems, not before.
- **Too many features, too fast.** Early on, features were added faster than they could be kept safe. A later trim
  froze new features, moved many into optional add-ons and retired three, one of them for being a security risk.
- **The better idea came late.** Keeping job settings in data files instead of the scripts' text removed a whole class
  of bugs. It was asked about weeks in, after many of those bugs had been patched one by one.
- **Limited time and budget.** The project is worked on in bursts, with months in between. That's why the weekly check
  and the start-here notes exist.

## What this doesn't promise

- An AI wrote this code, and it can be wrong. The tests, the checks and real use are what catch it, not trust.
- Your backups never depend on the app: they're plain scripts you can read. If in doubt, read the script, and try a
  restore.
