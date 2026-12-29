<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/readme/banner-dark-en.png">
    <img src="docs/readme/banner-light-en.png" width="100%" alt="Demiurgos — Your entire fictional world in one place.">
  </picture>
</p>

<p align="center">The local platform to write, organize and connect the lore of any universe.<br>Your files, your judgment, your canon.</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-D8BE98?style=for-the-badge&amp;labelColor=12110F" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/Status-Beta-FF7F11?style=for-the-badge&amp;labelColor=12110F" alt="Beta status">
  <img src="https://img.shields.io/badge/Local--first-524F56?style=for-the-badge&amp;labelColor=12110F" alt="Local-first">
</p>

<p align="center"><a href="README.md">Versión en español</a></p>

**Demiurgos** is a web application that installs on your computer and opens in your browser. It helps you write, organize and connect everything that belongs to a fictional world: characters, places, history, rules, references and those ideas that do not have a place yet.

You do not need to know how to program. Your worlds live in a folder of your own, as **Markdown** files (**OKF** format), and the application works offline.

> **Demiurgos is in beta and under active development.** It is free, its source code is open under the MIT license, and it is sustained by the community.

---

## In 30 seconds

- **What it is:** a local application to write and organize the lore of any fictional world.
- **What it includes:** wiki and editor, relationship graph, document importer, AI assistant and three free workshops.
- **What sets it apart:** the AI proposes and you approve every change; nothing is saved as canon without your decision.
- **Who is in control:** your worlds are your files on your computer. You can move, copy and back them up.
- **What it costs:** nothing. Everything is free; the code is MIT.

---

## A look inside

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/readme/screenshot-world-dark.png">
    <img src="docs/readme/screenshot-world-light.png" width="860" alt="A world view in Demiurgos: Lore, Characters, References and Relationships and Canon">
  </picture>
</p>

<p align="center"><sub>A world view: Lore, Characters, References and Relationships and Canon. The interface has light and dark modes.</sub></p>

---

## The three workshops

Demiurgos is organized into **workshops**: workspaces with a purpose of their own. There are three today, and all of them are free.

| Workshop | What it is for | What you can do |
| --- | --- | --- |
| **World Workshop** | The place where your world lives. | Write and edit **Lore**, **Characters** and **References** entries; explore the graph and **Relationships and Canon**; import documents; create characters with guided creation; export entries to PDF. |
| **Ideas Workshop** | A global bank for what does not belong to a world yet. | Save characters, relationships, settings, plots and concepts with type, tags and status; search them; materialize them in any world with a preview and proposed relationships. |
| **Tools Workshop** | Your library of creative methodologies. | Create your own skills by talking with the Co-creator, publish them to the library, activate them per world, and import, export or compare versions. |

### Ideas Workshop: an idea from anywhere

The **Ideas Workshop** is a global bank with no active world: it keeps everything that occurs to you before you decide which universe it belongs to. And you can capture it from wherever you are with **your own private Demiurgos bot on Telegram**.

1. **You create your bot.** You create your own Demiurgos bot on Telegram and link it to your installation. It is not a shared bot: it is yours.
2. **You send a message.** You write the idea without opening the application and without choosing a world.
3. **It lands in your Ideas Workshop.** The idea enters your bank with its type, tags and status, ready to search, edit or materialize.

Telegram capture is optional and requires an internet connection. When an idea is ready, you materialize it in the world you choose: you see a preview and the proposed relationships before the entry is created.

---

## You decide what is canon

The **Demiurgos Assistant** can search entities, read entries, propose edits, suggest relationships and work with `.docx` and `.pdf` documents and images you attach. When something involves writing, it shows you exactly what would change (a **diff**) and nothing is saved until you approve it.

It can also propose **creating folders and moving or renaming `.md` files** inside a world: you review a preview of the resulting structure and nothing moves until you approve it. The change is applied atomically, updates the section order and the graph, and can be undone from the same review.

**A concrete example.** You ask for a change to an entry: the assistant proposes the text, you see the diff and, when you approve, Demiurgos computes a SHA-256 fingerprint of the exact content. If the file changes even by a single comma before saving, the fingerprint no longer matches and the write is rejected. The confirmation is single-use; the local server is the only writer.

**How a change travels:**

```mermaid
flowchart LR
    A["You ask for a change"] --> B["The AI proposes"]
    B --> C["You see the diff"]
    C -->|Approve| D["SHA-256 fingerprint + single-use token"]
    C -->|Reject| E["Nothing is written"]
    D --> F["The local server writes"]
    F --> G["The graph is updated"]
```

- **The AI does not write your files.** It proposes; the application itself validates and writes only what you approve.
- **The AI does not grant permissions.** It cannot trigger a write or decide what is canon on its own.
- **It is optional.** You can use the wiki, editor, graph, importer, workshops and vault without configuring any assistant. If you enable it, you choose provider and model —local (Ollama, LM Studio) or compatible remote— and changing them does not touch your files or your rules.
- **It remembers your world.** The assistant keeps its own memory per world (facts, preferences and relationships) in a local database.
- **If something fails, it does not write.** If the provider fails or returns an invalid response, no write takes place: the app shows the reason and lets you retry.

---

## Your files and your privacy

Demiurgos runs on your computer and opens at `http://127.0.0.1:8000`. There is no mandatory cloud account and no server that must stay online for it to work.

- **Your worlds are folders.** They live in `Documents/Demiurgos` (or the folder you choose during onboarding), as Markdown files with a YAML header (**OKF** format). You can move that folder, copy it to another drive or back it up with whatever sync service you use.
- **Local vault.** A local account protects the installation. The password is optional; the recovery words (EFF-style) are shown only once. The application, wiki, graph, workshops and vault work offline.
- **Trash and history.** Deleted items go to a 30-day trash per file and per world; history keeps previous versions and lets you restore them. Importing and syncing save backups before writing.
- **Backup and restore.** You choose a local backup folder (synced providers such as Google Drive, OneDrive or iCloud are detected) and run copies whenever you want; restores are previewed before they are applied.
- **No surprise updates.** The top bar shows the installed version and checks the selected channel on open and when the app regains focus to alert you when an update is available; installing always requires your confirmation. You can also check for updates manually from **Profile → Updates** (Recommended or Preview channel). The installed version never gets blocked; if you need to repair or reinstall, running the installer again also repairs or updates without duplicating anything.
- **What leaves your computer.** Only what you decide: the release-channel version check, the install you confirm, the error reports you send, the Telegram idea capture you enable with your own bot and the bounded context received by the AI provider you configure. Demiurgos has no cloud service that receives your world.
- **Interface in Spanish and English**, with light and dark themes. The interface, conversation and content languages are configured independently.

---

## Today yes, today no, and what is under evaluation

**Today yes.** Wiki and editor with history and trash; entity graph and Relationships and Canon; Word, PDF, Markdown and Notion importer; Demiurgos Assistant; guided character creation; World, Ideas and Tools workshops; idea capture through your own private Telegram bot; local vault; backup and restore; export of a single entry or idea to PDF and DOCX; export of a whole world to a single Word document (.docx) with internal links between entries; local AI providers (Ollama, LM Studio) or compatible remote ones; Spanish and English interface; light and dark themes.

**Today no.** Multi-user collaboration; game-system-specific templates; exporting a whole world to PDF; remote or VPS deployment; macOS (unsupported for now) and Linux musl / Alpine.

**Under evaluation.** Importer performance with thousands of notes and resource consumption: there are no public measurements yet. Extensions are prioritized by community requests, with no committed dates.

---

## Does it replace Obsidian or Notion?

No. If you already have a workflow that works, Demiurgos does not force you to migrate: your files remain Markdown in your folder. It adds a canon workflow around them: ordered import, entity graph, structural conflicts and AI proposals that you approve. If your world lives in Word or Notion, the importer is the entry point; if you are already comfortable with plain Markdown, use it if you need that extra control.

---

## Install Demiurgos

It installs into your user folder and opens in the browser. **You do not need Python, Node or a compiler.** On Windows and Linux the install is a single file that already includes everything: `.exe` on Windows and `.run` on Linux. There are no tools to prepare and no internet is needed during the install. The Demiurgos installer does not ask for administrator rights to install; on Windows the first time shows a single administrator prompt (UAC) only to enable Windows long paths, which ship disabled by default.

macOS is **not supported for now**: there is no test machine available and its install is paused. The code keeps the macOS branch, but no artifacts are published and no support is offered.

The Windows and Linux installers and the channel script are public and readable: they verify signatures and checksums before running anything.

| System | Works? |
| --- | --- |
| Windows 10 / 11, 64-bit | Yes |
| Linux 64-bit (x86_64 or ARM64), glibc 2.28 or newer | Yes |
| macOS (unsupported for now), Linux musl / Alpine | No |

### Verifying signatures (optional, recommended)

The `.exe` and `.run` installers, in addition to the SHA-256, are published
**signed with [Minisign](https://jedisct1.github.io/minisign/)**. The Author's
public key is:

```text
RWQ3C9oZP5+p/ClFZOUCjPwsoPVsQyEblu82WCi0A9nEN5caSMR0K0iE
```

It is published here, in the source repository, **independently of the download
channel**: if the channel were ever compromised, it could not change this key
without the difference being visible. To verify an installer:

```bash
# Download the binary and its signature (.minisig) from the releases page, then:
minisign -Vm Demiurgos-Instalador-<version>-linux-x86_64.run \
  -P "RWQ3C9oZP5+p/ClFZOUCjPwsoPVsQyEblu82WCi0A9nEN5caSMR0K0iE"
```

It must print `Signature and comment signature verified`. If it does not verify,
**do not run the file**: it may have been altered in transit.

### 1. Prepare `git` and `minisign` (channel path only)

**Windows and Linux** do not need this step with their installer: the `.exe` and `.run` include everything. The channel path (below) does need `git` and `minisign`.

**Linux (channel path)**

```bash
# Debian / Ubuntu
sudo apt install git minisign
# Fedora: sudo dnf install git minisign
# Arch:   sudo pacman -S git minisign
```

### 2. Install Demiurgos

The official installers are downloaded from the install page and carry the version in the file name so two versions are easy to tell apart at a glance:

- Windows: `Demiurgos-Instalador-<version>.exe`
- Linux x86_64: `Demiurgos-Instalador-<version>-linux-x86_64.run`
- Linux ARM64: `Demiurgos-Instalador-<version>-linux-aarch64.run`

They are also listed on the [latest release](https://github.com/maar1223/demiurgos-releases/releases/latest), each with its SHA-256 beside it.

**Windows 10/11** — download and run the official installer:

[Download Demiurgos for Windows](https://demiurgos.app/en/install/)

It is a single `.exe` file (about 335 MB) with everything included: no internet is needed during the install. Double-click it, follow the wizard and watch the real extraction progress. At the end, Windows asks for a single administrator prompt to enable long paths. It is not Authenticode-signed yet: it is normal for Windows or the browser to warn; choose "Keep" or "More info → Run anyway". It is **Minisign-signed** by the Author: `Demiurgos-Instalador-<version>.exe.minisig` is published beside the SHA-256, and you can verify it as explained above.

**Linux 64-bit** — download and run the official installer:

[Download Demiurgos for Linux](https://demiurgos.app/en/install/)

It is a single `.run` file with everything included: no internet, `git`, `minisign`, Python or administrator rights needed. Make it executable and run it from a terminal:

```bash
chmod +x Demiurgos-Instalador-<version>-linux-x86_64.run
./Demiurgos-Instalador-<version>-linux-x86_64.run
```

On ARM64 use `Demiurgos-Instalador-<version>-linux-aarch64.run`. It installs into `~/.demiurgos` (or the folder you set with `DEMIURGOS_HOME`) and creates the applications menu entry and the desktop shortcut. Like the `.exe`, it has no platform code signature, but it is **Minisign-signed** by the Author: `Demiurgos-Instalador-<version>-linux-x86_64.run.minisig` is published beside the SHA-256, and you can verify it as explained above.

**Channel path (advanced Linux/Windows)**

```bash
curl -fsSL https://raw.githubusercontent.com/maar1223/demiurgos-releases/main/install.sh | bash
```

> The one-liner is convenience: it runs `install.sh` **before** verifying it, so
> for that first file you trust HTTPS and the channel. To verify before running,
> download `install.sh`, check its SHA-256 against the signed manifest
> (`SHA256SUMS` + `SHA256SUMS.minisig`), and only then run it.

The channel installer verifies the signatures and checksums of everything else before running anything. It takes a few minutes depending on your connection; do not close the window. On Linux it needs `git` and `minisign`; the `.run` file needs neither.

### 3. Open Demiurgos

| System | How to open it |
| --- | --- |
| **Linux** | Applications menu → **Demiurgos**. The browser opens. |
| **Windows** | Start menu → **Demiurgos**. The browser opens. |

The application is available at `http://127.0.0.1:8000`; if the browser does not open by itself, visit that address manually.

On first launch, the **onboarding** guides you through choosing the language, the folder for your worlds and creating a new world or importing an existing one. You can configure the AI assistant now or later from the Profile. Existing installations never go back to onboarding.

**First steps:** create an empty world or import an existing one (Markdown, Word `.docx`, PDF or Notion exports; the flow is upload → analyze read-only → review → approve → execute). Then open the wiki, open an entry and start writing. If you want, try the assistant in the side panel or save an idea in the Ideas Workshop.

<details>
<summary><b>Update, uninstall, change the data folder or troubleshoot</b></summary>

**Update.** The top bar alerts you when a new version is available on the channel you selected; open it and press **Install and restart**. You can also check for updates manually in **Profile → Updates** (Recommended or Preview channel). Nothing is installed without your confirmation. If you prefer to repair the installation or reinstall, running the same install command again also repairs or updates without duplicating anything.

**Uninstall.** Open **Profile → Uninstall** and confirm. The uninstaller stops the app, disables auto-start and removes the program, local state, shortcuts and Start Menu/desktop entries. Your worlds remain untouched in `Documents/Demiurgos` by default; check the delete-data option (or pass `--delete-data`) only if you want them removed. It is also available from the command line and, on Windows, from Settings → Installed apps.

```bash
# Linux
~/.demiurgos/current/scripts/start-demiurgos.sh uninstall
# Non-interactive: --yes   ·   Also delete your worlds: --delete-data
```

```powershell
# Windows
& "$env:LOCALAPPDATA\Demiurgos\current\scripts\start-demiurgos.ps1" uninstall
# Non-interactive: -Yes   ·   Also delete your worlds: -DeleteData
```

If you reinstall later, Demiurgos detects the worlds left behind and asks whether to use that data or start fresh in another folder.

**Change the data folder.** Use `--data-root PATH` during installation, or the setting inside the application.

**If something fails.** Logs live in `~/.demiurgos/logs/` (Linux) or `%LOCALAPPDATA%\Demiurgos\logs\` (Windows). Check the [full installation guide](docs/install/ONE_SCREEN_GUIDE.md) and the [supported systems matrix](docs/install/SUPPORT_MATRIX.md). For help, Linux users can generate a diagnostics bundle with `~/.demiurgos/current/scripts/collect-diagnostics.sh`; Windows users can attach the logs and use **Profile → Error report** inside the application.

</details>

---

## Free, open and community-driven

Demiurgos is **free** and its source code is open under the **MIT license** ([LICENSE](LICENSE)). You can use, study, modify and share the software, including in your own projects. There are no paid versions, per-module licenses or locked features.

The project is sustained by its community, not by the software:

- **Skool community.** Exclusive content, a space for worldbuilders and direct accompaniment from the author for people who use the tool.
- **YouTube channel.** Free information about Demiurgos so more people use it, contribute ideas for its development and maintenance, and report bugs.
- **Future workshops.** They are defined by community requests recorded in GitHub Issues. If the community does not need them or does not ask for them, they are not scheduled; if it asks for them, they are built and they are free.

The public record of bugs and requests lives in [GitHub Issues](https://github.com/maar1223/Demiurgos/issues); Skool and YouTube are community and learning spaces, not the only archive of the project.

Did you find a bug or have an idea? You can send a report from **Profile → Error report** or open an issue on [GitHub](https://github.com/maar1223/Demiurgos/issues). Community ideas and requests define what gets built next.

<details>
<summary><b>For developers and advanced configuration</b></summary>

Demiurgos runs as a local application at `127.0.0.1`; remote or VPS deployment is outside the scope of the MVP.

**Work from source**

```bash
git clone https://github.com/maar1223/Demiurgos.git
cd Demiurgos
python3 -m venv .venv
.venv/bin/pip install -r src/tools/demiurgos-suite/requirements.txt
cd frontend && npm install && cd ..
./scripts/start-demiurgos.sh start
```

Tests: `pytest src/tools/demiurgos-suite/wiki/tests/` and `cd frontend && npm test`.

**Environment variable configuration**

You do not need a `.env` file for the vault. The most useful variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `DEMIURGOS_LANGUAGE` | `es` | Interface language. |
| `DEMIURGOS_API_PORT` / `DEMIURGOS_GATEWAY_PORT` | `8000` / `8642` | Change them if a port is taken. |
| `DEMIURGOS_AUTH_MODE` | `local-dev` | `local-dev` (local session) or `credentials` (password vault). |
| `DEMIURGOS_TEXT_PROVIDER` / `DEMIURGOS_TEXT_ENDPOINT` / `DEMIURGOS_TEXT_MODEL` | opencode-go | Assistant provider. |
| `DEMIURGOS_DATA_ROOT` | `Documentos/Demiurgos` | Data folder (does not write the pointer; use `--data-root` to make it permanent). |

The full reference is in [`.env.example`](.env.example).

**Technical documentation**

- [Platform constitution](docs/architecture/demiurgos-platform.md)
- [Content vs. state](docs/architecture/CONTENT_AND_STATE.md)
- [Detailed installation guide](docs/install/ONE_SCREEN_GUIDE.md)
- [Support matrix](docs/install/SUPPORT_MATRIX.md)
- [Releasing and versioning](docs/RELEASING.md)

</details>

---

<p align="center">
  Built by <a href="https://github.com/maar1223">@maar1223</a><br>
  <a href="LICENSE">MIT License</a> · <a href="README.md">Versión en español</a>
</p>

<p align="center"><em>“Assume nothing. If in doubt, look for the context in the project.”</em></p>
