# PrintDesk

A GTK 4 desktop front-end for CUPS, built for Linux.

## Features

- Submit PDF and image files to a CUPS printer.
- Preview the first page of selected PDFs and selected images before printing (PDF preview uses Poppler's `pdftoppm`).
- Monitor printer reachability and disable printing while the device is unreachable.
- Periodically recheck the printer and notify you when it reconnects.
- View the active CUPS print queue and cancel queued jobs.
- Inspect printer status and device URI.
- Show ink/toner information when a compatible HPLIP `hp-levels` utility and printer are available.
- View completed print jobs when the CUPS server retains job history.
- Choose a built-in theme and accent color.
- GTK startup splash screen.

## Requirements

- Python 3
- GTK 4
- PyGObject
- CUPS client commands: `lp`, `lpstat`, and `cancel`
- Optional: Poppler (`pdftoppm`) for PDF previews; on openSUSE Tumbleweed install with `sudo zypper install poppler-tools`.

On openSUSE Tumbleweed, install the GTK 4 introspection bindings and CUPS client tools from the distribution repositories. Package names can vary with the installed Python version.

## Run

```bash
python3 printdesk.py
```

## Notes and limitations

- Network reachability is checked against the printer's CUPS device URI. A reachable TCP port does not guarantee that the printer has paper, ink, or no internal error.
- Ink/toner reporting is vendor- and model-dependent. PrintDesk only displays it when HPLIP's `hp-levels` tool is installed and returns data.
- Completed-job history depends on the CUPS server's history-retention settings.
- The live preview shows the first selected file; PDF preview requires `pdftoppm`. Printing itself does not depend on the preview renderer.
- A universal tray icon is not included: modern GTK 4 desktops, especially Wayland sessions, do not provide one consistent cross-desktop tray API. PrintDesk uses a desktop notification when a previously unreachable printer reconnects.

## Configuration

Settings are stored in:

```
~/.config/printdesk/settings.json
```
