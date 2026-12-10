# Desktop shortcuts on first install (both platforms)

Objective: the installer creates BOTH the applications-menu entry and the visible
Desktop icon on every new device, on Windows and Linux.
Branch: `feat/desktop-shortcut-on-install` (from `origin/master`).
Delivery: one PR. Test runner: `pytest`.

## Specs

- **S1 — the installer writes both entries.**
  `scripts/install-demiurgos.ps1` and `scripts/install-demiurgos.sh` currently
  write only the menu entry; the Desktop icon is opt-in
  (`start-demiurgos.ps1 install -Desktop` / `start-demiurgos.sh install --desktop`).
  Owner decision (2026-12-10): both are created by the initial install.

- **S2 — Linux marks the entry trusted (best effort).**
  A `.desktop` copied into the Desktop folder shows "Untrusted application
  launcher" on GNOME/Nautilus until `metadata::trusted` is set. When `gio` is
  available the installer sets it; when it is not, the copy still happens and the
  installer says so. The menu entry keeps today's byte-identical template
  substitution.

- **S3 — the repair path still repairs both.**
  `start-demiurgos.ps1 install` / `start-demiurgos.sh install` write both entries
  without needing a flag. The old `-Desktop` / `--desktop` flag is still accepted
  (no-op, kept for compatibility) so existing scripts and docs keep working.

- **S4 — non-goal.** No change to where the shortcuts point, the icon, or the
  PowerShell 5.1 hosting rule.

## Tasks

| ID | Spec | Route | Status | Commit |
|----|------|-------|--------|--------|
| T1 | S1, S3 (Windows) | inline | done | a92c5784 |
| T2 | S1, S2, S3 (POSIX) | inline | done | a92c5784 |

## Log

- L1 (verbatim): "por cierto, una pregunta, en windows como se hace para entrar a Demiurgos? yo habia hecho que en mi pc con linux se creara tanto un acceso directo en el escritorio como un acceso desde el menu de aplicaciones, pero en esta instalacion no se creo ninguno de los 2 al instalarse Demiurgos. Quiero que podamos resolver eso, y que se resuelva desde la instalacion inicial en todos los dispositivos nuevos"
- L2: decision — "Ambas plataformas por defecto", with best-effort `gio` trust marking on Linux.
- L3 (diagnosis, 2026-12-10): no shortcut existed on this PC because the installer never ran here (the machine was set up from the migration bundle plus the launcher). The rule is documented in both installers: menu entry always, Desktop opt-in ("intrusive" on Windows, "Untrusted application launcher" on Linux).
- Risk: item 5 (installers) — an independent verifier runs after the change's own checks.
