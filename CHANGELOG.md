# Changelog

## 1.7 – 2026-12-29

- The quick preview (space bar) has a new design:
  - Pictures lie on a soft glow of their own colours, with round corners and a shadow. The window opens in the shape of the picture.
  - Folders and files without a preview show a large icon with the most important details.
  - PDF files have buttons for the pages, music shows title and artist, music and videos have a new player bar.
  - Arrows at the sides go to the previous and next file; they appear while the pointer moves.
  - With several files selected, the preview goes through the selection.
  - Share button in the title bar.

## 1.6.1 – 2026-12-28

- Menu for files and folders: “Open in terminal” (folders) and “Run in terminal” (programs and scripts that may be run) are in the first level now, “Extract here” always is as well.
- Fixed: entries such as “Extract here” from a Nemo action were left out even when Monterra Files could not offer the same itself. They now appear in its place.
- More kinds of archives are recognised (lzip, lz4, arj and others).

## 1.6 – 2026-12-28

- The menu for files and folders is much shorter: a row of icons at the top (cut, copy, paste, rename, trash), the most important entries below, and the rest in the submenus “Open in”, “Edit” and “Organise”. Nothing is lost, and all shortcuts stay the same.
- Nemo actions that do the same as an entry of the menu (such as a second “Compress …”) are left out. More than two actions move to a submenu of their own.
- The properties window has a new design: large preview with name and tags at the top, cards with clear lines, sections that open with a click anywhere on their title, and a height that follows the contents. Checksums can be copied with one click. The name is no longer selected when the window opens.
- New program icon: a large folder with the small Monterra sign.
- The graphical installer also starts when the terminal does not know the name of the Wayland display.

## 1.5 – 2026-12-26

Monterra Files is made for Wayland only now.

- X11 support is gone, about 370 lines of code with it: no blur computed by the program, no reading of other windows. The Cinnamon extension “Monterra Files Blur” (now version 1.2) does all of the blurring.
- The installer asks for a Wayland session. Removing works in every session. If you log in to an X11 session anyway, folders open with Nemo there, even while Monterra Files is the default.
- Fixed for Cinnamon 6.8: desktop picture and desktop icons could be missing in the blur, which left grey areas and dark corners. Cinnamon keeps them in groups of their own now.
- Fixed: updating in the terminal with `--yes` no longer makes Nemo the default again.
- Nemo actions: `%X` (number of an X11 window) is empty, scripts get the window size without a position. Wayland knows neither.

## 1.4.4 – 2026-12-25

- Menus are transparent now, and what lies behind them is blurred. 25 % is preset; the strength can be set under Preferences → View → Transparency → Menus (0 = opaque). In X11 sessions the program blurs itself, under Wayland the Cinnamon extension does (now version 1.1). While the extension is switched off, menus stay opaque.
- Wayland: other windows below a transparent window can no longer shine through sharply.

## 1.4.3 – 2026-12-25

- Menus have a new look: more room inside, round corners, a soft shadow, inset separators, and submenus with a little distance to the menu they belong to. Menus without check marks no longer have an empty column on the left. The colours still come from your theme.

## 1.4.2 – 2026-12-25

- The program no longer gets stuck when a network drive does not answer, for example after the connection was lost or while the server is switched off. Before, it ran without ever showing a window and could not be ended. Now the window opens at once, the drive is shown with a message, and its files are back as soon as it answers again.
- If a start should ever get stuck again, `~/.cache/monterra-files/log.txt` names the place after 15 seconds.

## 1.4.1 – 2026-12-24

- Icon view: the dot of a tag no longer covers the first letter of a long name, and names broken into two lines get no additional hyphen.

## 1.4 – 2026-12-24

Every function was tested once more, among other things in a Wayland session with Cinnamon. This is what came out of it.

Faster
- Folders with many files: “Select all” no longer freezes the column view (before: minutes with 20,000 files, now about half a second) and is about three times faster in the list. Selecting single files is much faster as well.
- Closed windows, lists and property windows give their memory back.

Corrected
- Up, properties and the address field work in folders whose path contains “monterra-”.
- Copies and files moved to another drive keep their tag, their own icon and their emblems, and copies appear in the list of the tag.
- “Show in folder” of other programs works as soon as Monterra Files becomes the standard, not only after the next start.
- Moving a recently used file to the trash moves the file, not only its entry in the list.
- A folder and files inside it that are selected together are deleted or moved without an error message.
- “Undo” in the message after deleting only undoes the deletion, never something newer.
- Large previews and pictures in the details appear at once, also for videos.
- List: all columns fit into the window right after the start. With groups, the arrow keys skip the titles instead of losing the selection. Files can also be dragged with Ctrl held down from the beginning.
- The number of items of a folder is up to date after dropping files on it.
- Folder tree: new, deleted and hidden folders appear and disappear at once.
- Permissions can be changed after renaming in the same property window.
- “Back” leaves a search. Clearing the search field while searching for text in files updates the results.
- “Empty trash” becomes available as soon as something lies in the trash.
- Copying to the other pane is only offered where files can be put. The preferences open only once.
- Links in the folder of the templates can no longer lead in circles. Short texts in old encodings are shown correctly.

## 1.3.3 – 2026-12-24

- A file or folder has only one tag at a time: a new tag replaces the old one, choosing the same tag again removes it. Files that already have several show the latest one.

## 1.3.2 – 2026-12-23

- List: files can be dragged from anywhere in their row, not only from the icon or the name. A selection frame starts in the empty area, or with Ctrl or Shift beside a name.

## 1.3.1 – 2026-12-23

- The selection keeps its colour while a menu, the progress window or another window is open. Before, it turned grey and back again.
- List: a double click on the name or icon opens the file, not only one beside the name. The same for files in the column view.
- List: after “Back” the list stays where it is, instead of moving the selected folder to the top.
- The progress window no longer takes the keyboard away from the main window.

## 1.3 – 2026-12-23

- Wayland: the window is really transparent now, and what lies behind it is blurred – desktop, widgets and other windows, live. Before, only a computed copy of the desktop picture was shown, so the sliders seemed to change nothing but the brightness.
- For this the installer adds the small Cinnamon extension “Monterra Files Blur”. It works in Wayland sessions only; in X11 sessions the program keeps doing it itself.

## 1.2.1 – 2026-12-23

The whole program was checked for errors, and leftovers without a function were removed.

- “Use as the default” now also changes the file manager pinned in the dock (and in the favourites of the menu). Until now “New Window” there kept opening Nemo. Switching back to Nemo changes the entry back as well.
- Renaming many files is now all or nothing: after an error every file gets its old name back.
- Undoing a move to another drive also brings back empty folders and the rights of the folders, and leaves no empty folders behind.
- “Redo” of a restore no longer takes an older file of the same name from the trash.
- Undoing changed permissions also works in folders that were closed before.
- An error that was solved with “Try again” is no longer reported afterwards.
- Column view: switching to another view shows the folder you are in, new folders can be named at once, columns of deleted folders disappear.
- Properties of files and folders together count the files and no longer report unreadable contents.
- Damaged dates no longer stop a folder from being shown.
- A search stays in its tab, and renamed hits stay in the results.
- Saved web links open in the browser. Preview pictures appear in both panes. Page Up and Page Down work in the compact view.

## 1.2 – 2026-12-23

- What lies behind the transparent areas appears blurred, desktop picture and other windows alike. The strength is fixed. Under Wayland only the desktop picture shows through.

## 1.1.2 – 2026-12-23

- Default transparency: sidebar 0 %, file area 10 %.

## 1.1.1 – 2026-12-23

- Removed the blurred desktop picture. The transparency stays as it was.

## 1.1 – 2026-12-23

- Transparency for the sidebar and the file area, each with its own slider (Preferences → View).
- The desktop picture behind it is blurred; the strength is adjustable, 0 % switches the blur off.
- Fixed the arrows in the column view and the line between two panes.

## 1.0.1 – 2026-12-22

- A copy that hangs in the background no longer blocks new windows.
- If a window cannot be built with the saved settings, it opens with the standard settings.
- The view of each folder, tags and column widths are now really saved.
- Errors are written to `~/.cache/monterra-files/log.txt`.

## 1.0 – 2026-12-22

First version.
