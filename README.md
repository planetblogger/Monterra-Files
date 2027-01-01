# Monterra Files

> **Deutsch:** [README.de.md](README.de.md)

The file manager of the **Monterra** family for Linux Mint / Cinnamon: a floating sidebar, five views and the functions you know from Nemo. Colours, window buttons and icons come from the active theme, light or dark, in every accent colour.

![Monterra Files](previews/monterra-files.jpg)

> **Only for Linux Mint 27 Cinnamon (Wayland).** All apps of the Monterra series are developed and optimised exclusively for Linux Mint 27 Cinnamon (Wayland). There is no X11 support any more.

| Five views | Gallery and quick preview |
|---|---|
| ![Five views](previews/five-views.jpg) | ![Gallery and quick preview](previews/gallery-preview.jpg) |
| **Two panes** | **Transparency with blur** |
| ![Two panes](previews/two-panes.jpg) | ![Transparency with blur](previews/transparency.jpg) |
| **Short menu** | **Properties** |
| ![Short menu](previews/context-menu.jpg) | ![Properties](previews/properties.jpg) |

![New quick preview](previews/quick-preview.jpg)

## Installation

```bash
bash install.sh
```

No password needed, everything goes into your home folder. The window asks whether Monterra Files should become the default file manager. Nemo stays installed and keeps drawing the desktop.

- In the terminal: `bash install.sh --text --yes --default=yes|no --lang=de|en|es`
- Remove: in the same window or `bash install.sh --remove`. Nemo is the default again afterwards.

**Needs a Wayland session:** choose “Cinnamon (Wayland)” on the login screen. Made for Linux Mint 27 with Cinnamon 6.8. Monterra Files cannot be installed in an X11 session (removing it works); folders open with Nemo there.

Needs `python3-gi python3-gi-cairo gir1.2-gtk-3.0`. Archives are handled by `file-roller`.

## Features

- **Views:** icons, list with unfolding folders, compact, columns, gallery. Group, sort, zoom with Ctrl+wheel; every folder remembers its view.
- **Transparency** for the sidebar, the file area and the menus, set separately; what lies behind appears blurred (Preferences → View). The Cinnamon extension “Monterra Files Blur” does this; the installer adds it.
- **Two panes (F3), tabs, folder tree, path bar, details panel.**
- **Quick preview with the space bar:** pictures, text, PDF, music and videos.
- **Files:** copy and move with progress, pause and queue, merging of folders, undo and redo, trash with restore, renaming many files at once.
- **Search** by name, content, type and date, also with regular expressions.
- **Nemo actions, Nemo scripts and templates** appear in the context menu; bookmarks and starred files are shared.
- **Drives and servers:** mount, eject, format; SFTP, Samba, FTP, WebDAV, NFS.
- **Tags, folder colours, emblems, own icons, permissions, checksums, open as administrator.**

## Limits

- Nemo extensions (libraries and nemo-python) cannot be loaded. Extracting, folder colours and checksums are built in; for others there is “Go → Open in Nemo”.
- The desktop and its icons are still managed by Nemo.
- “Undo” does not bring back replaced files.

## Tests

`python3 tests/test_ops.py` (file operations), `dbus-run-session -- python3 tests/test_ui.py` and `… tests/test_functions.py` (user interface, all functions; in a Wayland session).

## The Monterra series

One look for the whole desktop. The other apps of the series:

| App | What it is |
|---|---|
| **[Monterra](https://github.com/planetblogger/Monterra)** | The theme itself: light and dark, dock, menu bar, 13 accent colours, icons and wallpapers |
| **[Monterra AVision Center](https://github.com/planetblogger/Monterra-AVision-Center)** | Media centre for pictures, videos, music, web radio, IPTV, YouTube and media libraries |
| **[Monterra Disc Player](https://github.com/planetblogger/Monterra-Disc-Player)** | DVD and Blu-ray player with disc menus |
| **[Monterra Analog Audio Recorder](https://github.com/planetblogger/Monterra-Analog-Audio-Recorder)** | Plays and records vinyl, cassettes and tapes, with VU meters |
| **[Monterra Extension Suite](https://github.com/planetblogger/Monterra-Extension-Suite)** | Five desktop widgets: Weather, To-Do, Notes, Clock, Media Reminder |
| **[Monterra Wallpaper Pack (4-Seasons)](https://github.com/planetblogger/Monterra-Wallpaper-Pack-4-Seasons)** | Eight 4K wallpapers with gentle motion, also for lock and login screen |
| **[Monterra Cleaner](https://github.com/planetblogger/Monterra-Cleaner)** | Safely removes what programs leave behind |

![The Monterra series](previews/monterra-series.jpg)

## Licence

GPL-3.0-or-later. Interface icons: [Phosphor](https://phosphoricons.com) (MIT). Developed with the help of AI.
