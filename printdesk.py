#!/usr/bin/env python3
"""PrintDesk — a GTK 4 desktop front-end for CUPS."""
import json, os, subprocess, sys, threading, time, socket, tempfile
from pathlib import Path
from urllib.parse import urlsplit

try:
    import gi
    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk, Gio, GLib, Gdk, GdkPixbuf, Pango
except Exception as exc:
    print("PrintDesk requires GTK 4 and PyGObject.", file=sys.stderr)
    raise

APP_ID = "io.github.printdesk.PrintDesk"
CONFIG_DIR = Path.home() / ".config" / "printdesk"
CONFIG_FILE = CONFIG_DIR / "settings.json"
DEFAULTS = {
    "theme": "System", "accent": "#7c6cff", "printer": "",
    "paper": "A4", "copies": 1, "color": True
}
PALETTES = {
    "Midnight": ("#171821", "#222431", "#f1f0f8", "#aaaabd"),
    "Graphite": ("#202326", "#2b3035", "#f1f3f4", "#b8c0c8"),
    "Dracula": ("#282a36", "#343746", "#f8f8f2", "#bdc0d0"),
    "Nord": ("#2e3440", "#3b4252", "#eceff4", "#c5cedb"),
    "Light": ("#f4f5f8", "#ffffff", "#20212a", "#626575"),
    "System": (None, None, None, None),
}

def run(args, timeout=8):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:
        return 1, str(e)

def load_settings():
    try:
        data = json.loads(CONFIG_FILE.read_text())
        return {**DEFAULTS, **data}
    except Exception:
        return DEFAULTS.copy()

def save_settings(settings):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(settings, indent=2))

class PrintDesk(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.settings = load_settings()
        self.window = None
        self.queue_timer = None
        self.printer_timer = None
        self.printer_online = False
        self.network_check_running = False
        self.last_printer_online = None
        self.details_timer = None
        self.connect("activate", self.on_activate)
        self.connect("open", self.on_open)

    def on_open(self, app, files, hint):
        self.on_activate(app)
        paths = [f.get_path() for f in files if f.get_path()]
        if paths:
            self.files = paths
            if hasattr(self, "selected_label"):
                self.selected_label.set_text(f"{len(paths)} file(s) selected")
            self.update_preview(paths[0], len(paths))
            self.print_files(paths)

    def on_activate(self, app):
        if self.window:
            self.window.present()
            return
        self.show_splash()

    def show_splash(self):
        splash = Gtk.ApplicationWindow(application=self, title="PrintDesk")
        splash.set_default_size(360, 240)
        splash.set_resizable(False)
        splash.set_deletable(False)
        splash.set_child(self.make_splash_content())
        self.apply_css(splash)
        splash.present()
        GLib.timeout_add(850, self.finish_startup, splash)

    def make_splash_content(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_halign(Gtk.Align.CENTER); box.set_valign(Gtk.Align.CENTER)
        box.set_margin_top(28); box.set_margin_bottom(28)
        icon = Gtk.Image.new_from_icon_name("printer-symbolic")
        icon.set_pixel_size(72)
        icon.add_css_class("splash-icon")
        box.append(icon)
        title = Gtk.Label(label="PrintDesk")
        title.add_css_class("splash-title")
        box.append(title)
        sub = Gtk.Label(label="Your printing, under control.")
        sub.add_css_class("muted")
        box.append(sub)
        spin = Gtk.Spinner()
        spin.start()
        box.append(spin)
        loading = Gtk.Label(label="Connecting to CUPS…")
        loading.add_css_class("muted")
        box.append(loading)
        return box

    def finish_startup(self, splash):
        splash.close()
        self.build_window()
        self.window.present()
        self.refresh_all()
        return GLib.SOURCE_REMOVE

    def build_window(self):
        self.window = Gtk.ApplicationWindow(application=self, title="PrintDesk")
        self.window.set_default_size(980, 680)
        self.window.set_size_request(760, 540)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        header = Gtk.HeaderBar()
        header.set_title_widget(Gtk.Label(label="PrintDesk"))
        self.window.set_titlebar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        sidebar.set_size_request(190, -1)
        sidebar.set_margin_top(18); sidebar.set_margin_start(12); sidebar.set_margin_end(10)
        sidebar.add_css_class("sidebar")
        self.stack = Gtk.Stack()
        self.stack.set_hexpand(True); self.stack.set_vexpand(True)
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(150)
        for label, icon, name in [
            ("Home", "go-home-symbolic", "home"),
            ("Print Queue", "view-list-symbolic", "queue"),
            ("Appearance", "applications-graphics-symbolic", "appearance"),
            ("Printer Details", "printer-symbolic", "details"),
            ("Print History", "document-open-recent-symbolic", "history"),
        ]:
            b = Gtk.Button()
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            im = Gtk.Image.new_from_icon_name(icon)
            row.append(im); row.append(Gtk.Label(label=label, xalign=0))
            b.set_child(row); b.add_css_class("nav-button")
            b.connect("clicked", lambda _b, n=name: self.stack.set_visible_child_name(n))
            sidebar.append(b)
        sidebar.append(Gtk.Box(vexpand=True))
        about = Gtk.Label(label="CUPS desktop client")
        about.add_css_class("muted"); sidebar.append(about)
        body.append(sidebar)

        self.home_page = self.make_home_page()
        self.queue_page = self.make_queue_page()
        self.appearance_page = self.make_appearance_page()
        self.details_page = self.make_details_page()
        self.history_page = self.make_history_page()
        self.stack.add_named(self.make_scroll_page(self.home_page), "home")
        self.stack.add_named(self.make_scroll_page(self.queue_page), "queue")
        self.stack.add_named(self.make_scroll_page(self.appearance_page), "appearance")
        self.stack.add_named(self.make_scroll_page(self.details_page), "details")
        self.stack.add_named(self.make_scroll_page(self.history_page), "history")
        body.append(self.stack)
        body.set_hexpand(True)
        outer.append(body)
        self.window.set_child(outer)
        self.apply_css(self.window)
        self.window.connect("close-request", self.on_close)

    def make_scroll_page(self, content):
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_kinetic_scrolling(True)
        scroller.set_hexpand(True)
        scroller.set_vexpand(True)
        scroller.set_child(content)
        return scroller

    def prepare_output_label(self, label):
        label.set_selectable(True)
        label.set_wrap(True)
        label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        label.set_max_width_chars(88)
        label.set_hexpand(True)
        label.set_halign(Gtk.Align.FILL)
        label.add_css_class("technical-output")
        return label

    def card(self, title, subtitle=None):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.add_css_class("card")
        box.set_margin_top(14); box.set_margin_bottom(2)
        box.set_margin_start(18); box.set_margin_end(18)
        head = Gtk.Label(label=title, xalign=0); head.add_css_class("card-title")
        box.append(head)
        if subtitle:
            lab = Gtk.Label(label=subtitle, xalign=0, wrap=True)
            lab.add_css_class("muted"); box.append(lab)
        return box

    def make_home_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        page.set_hexpand(True)
        title = Gtk.Label(label="Print documents", xalign=0)
        title.add_css_class("page-title")
        title.set_margin_top(22); title.set_margin_start(20)
        page.append(title)

        self.status_label = Gtk.Label(label="Checking printer…", xalign=0)
        self.status_label.add_css_class("status")
        status_card = self.card("Printer status")
        status_card.append(self.status_label)
        check = Gtk.Button(label="Check connection")
        check.set_halign(Gtk.Align.START); check.connect("clicked", lambda *_: self.refresh_printer())
        status_card.append(check); page.append(status_card)

        file_card = self.card("Choose files", "Select PDF or image files, or open them with PrintDesk from your file manager.")
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        browse = Gtk.Button(label="Browse files…")
        browse.add_css_class("suggested-action"); browse.connect("clicked", self.choose_files)
        actions.append(browse)
        self.selected_label = Gtk.Label(label="No files selected", xalign=0)
        self.selected_label.add_css_class("muted")
        actions.append(self.selected_label)
        file_card.append(actions)
        page.append(file_card)

        preview_card = self.card(
            "Live Preview",
            "A first-page preview appears here when you select a PDF or image."
        )
        self.preview_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.preview_box.set_halign(Gtk.Align.FILL)
        self.preview_box.set_hexpand(True)
        self.preview_box.set_size_request(-1, 300)
        self.preview_box.add_css_class("preview-placeholder")
        self.preview_picture = Gtk.Picture()
        self.preview_picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        self.preview_picture.set_can_shrink(True)
        self.preview_picture.set_size_request(360, 250)
        self.preview_picture.set_hexpand(True)
        self.preview_picture.set_vexpand(True)
        self.preview_picture.set_visible(False)
        self.preview_box.append(self.preview_picture)
        self.preview_controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.preview_controls.set_halign(Gtk.Align.CENTER)
        self.preview_prev = Gtk.Button(label="← Previous")
        self.preview_prev.connect("clicked", self.previous_preview_page)
        self.preview_next = Gtk.Button(label="Next →")
        self.preview_next.connect("clicked", self.next_preview_page)
        self.preview_page_label = Gtk.Label(label="Page —")
        self.preview_controls.append(self.preview_prev)
        self.preview_controls.append(self.preview_page_label)
        self.preview_controls.append(self.preview_next)
        self.preview_controls.set_visible(False)
        self.preview_box.append(self.preview_controls)
        self.preview_label = Gtk.Label(
            label="Choose a PDF or image to see its preview",
            xalign=0.5,
            wrap=True
        )
        self.preview_label.add_css_class("muted")
        self.preview_box.append(self.preview_label)
        preview_card.append(self.preview_box)
        page.append(preview_card)

        settings = self.card("Print settings")
        grid = Gtk.Grid(column_spacing=16, row_spacing=10)
        grid.set_margin_top(4)
        grid.attach(Gtk.Label(label="Printer", xalign=0), 0, 0, 1, 1)
        self.printer_combo = Gtk.DropDown.new_from_strings(["Loading printers…"])
        self.printer_combo.connect("notify::selected", self.on_printer_changed)
        grid.attach(self.printer_combo, 1, 0, 1, 1)
        grid.attach(Gtk.Label(label="Copies", xalign=0), 0, 1, 1, 1)
        self.copies_spin = Gtk.SpinButton.new_with_range(1, 99, 1)
        self.copies_spin.set_value(int(self.settings.get("copies", 1)))
        grid.attach(self.copies_spin, 1, 1, 1, 1)
        grid.attach(Gtk.Label(label="Paper size", xalign=0), 0, 2, 1, 1)
        self.paper_combo = Gtk.DropDown.new_from_strings(["A4", "Letter", "Legal", "A5"])
        self.paper_combo.set_selected(["A4","Letter","Legal","A5"].index(self.settings.get("paper","A4")) if self.settings.get("paper") in ["A4","Letter","Legal","A5"] else 0)
        grid.attach(self.paper_combo, 1, 2, 1, 1)
        self.color_check = Gtk.CheckButton(label="Print in color")
        self.color_check.set_active(bool(self.settings.get("color", True)))
        grid.attach(self.color_check, 0, 3, 2, 1)
        settings.append(grid)
        print_btn = Gtk.Button(label="Print selected files")
        self.print_button = print_btn
        print_btn.set_sensitive(False)
        print_btn.add_css_class("suggested-action")
        print_btn.set_halign(Gtk.Align.START)
        print_btn.connect("clicked", self.print_selected)
        settings.append(print_btn)
        page.append(settings)
        page.append(Gtk.Box(vexpand=True))
        return page

    def make_queue_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        title = Gtk.Label(label="Print queue", xalign=0); title.add_css_class("page-title")
        title.set_margin_top(22); title.set_margin_start(20); page.append(title)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.set_margin_start(20)
        refresh = Gtk.Button(label="Refresh"); refresh.connect("clicked", lambda *_: self.refresh_queue())
        cancel = Gtk.Button(label="Cancel all jobs"); cancel.connect("clicked", self.cancel_all)
        row.append(refresh); row.append(cancel); page.append(row)
        self.queue_text = Gtk.Label(label="Queue has not been refreshed.", xalign=0, yalign=0)
        self.prepare_output_label(self.queue_text)
        self.queue_text.set_margin_start(20); self.queue_text.set_margin_top(12)
        page.append(self.queue_text)
        page.append(Gtk.Box(vexpand=True))
        return page

    def make_appearance_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        title = Gtk.Label(label="Appearance", xalign=0); title.add_css_class("page-title")
        title.set_margin_top(22); title.set_margin_start(20); page.append(title)
        card = self.card("Personalize PrintDesk", "Choose a built-in palette and accent color. Changes are saved for your next launch.")
        grid = Gtk.Grid(column_spacing=12, row_spacing=12)
        grid.attach(Gtk.Label(label="Theme", xalign=0), 0, 0, 1, 1)
        self.theme_combo = Gtk.DropDown.new_from_strings(list(PALETTES.keys()))
        self.theme_combo.set_selected(list(PALETTES.keys()).index(self.settings.get("theme","System")) if self.settings.get("theme") in PALETTES else 0)
        grid.attach(self.theme_combo, 1, 0, 1, 1)
        grid.attach(Gtk.Label(label="Accent color", xalign=0), 0, 1, 1, 1)
        self.accent_entry = Gtk.Entry()
        self.accent_entry.set_text(self.settings.get("accent", DEFAULTS["accent"]))
        self.accent_entry.set_placeholder_text("#7c6cff")
        grid.attach(self.accent_entry, 1, 1, 1, 1)
        apply = Gtk.Button(label="Apply appearance")
        apply.add_css_class("suggested-action")
        apply.connect("clicked", self.save_appearance)
        grid.attach(apply, 0, 2, 2, 1)
        card.append(grid); page.append(card)
        info = Gtk.Label(label="Themes use GTK CSS while keeping native GTK controls and accessibility behavior.", xalign=0, wrap=True)
        info.add_css_class("muted"); info.set_margin_start(22); info.set_margin_end(22)
        page.append(info); page.append(Gtk.Box(vexpand=True))
        return page

    def choose_files(self, *_):
        dialog = Gtk.FileChooserNative(title="Choose files to print", transient_for=self.window,
            action=Gtk.FileChooserAction.OPEN, accept_label="Select", cancel_label="Cancel")
        dialog.set_select_multiple(True)
        filt = Gtk.FileFilter(); filt.set_name("PDF and image files")
        for pattern in ("*.pdf","*.png","*.jpg","*.jpeg","*.tif","*.tiff","*.webp","*.bmp"):
            filt.add_pattern(pattern)
        dialog.add_filter(filt)
        dialog.connect("response", self.on_file_dialog_response)
        dialog.show()

    def on_file_dialog_response(self, dialog, response):
        if response == Gtk.ResponseType.ACCEPT:
            model = dialog.get_files()
            self.files = []
            for i in range(model.get_n_items()):
                f = model.get_item(i)
                if f.get_path(): self.files.append(f.get_path())
            self.selected_label.set_text(f"{len(self.files)} file(s) selected")
            if self.files:
                self.update_preview(self.files[0], len(self.files))
        dialog.destroy()

    def update_preview(self, path, file_count=1, page=1):
        """Render an image or the requested PDF page for the live preview."""
        if not hasattr(self, "preview_label"):
            return
        self._preview_generation = getattr(self, "_preview_generation", 0) + 1
        generation = self._preview_generation
        self.preview_picture.set_visible(False)
        self.preview_picture.set_paintable(None)
        suffix = Path(path).suffix.lower()
        self._preview_source = path
        self._preview_page = max(1, int(page))
        self._preview_page_count = 1
        self.preview_controls.set_visible(False)
        self.preview_label.set_text("Preparing preview…")

        def worker():
            preview_path = path
            temp_dir = None
            message = ""
            if suffix == ".pdf":
                import shutil
                renderer = shutil.which("pdftoppm")
                if not renderer:
                    message = "PDF preview needs Poppler. Install it with: sudo zypper install poppler-tools"
                    GLib.idle_add(self.finish_preview, generation, None, message, file_count)
                    return
                temp_dir = tempfile.mkdtemp(prefix="printdesk-preview-")
                import shutil
                pdfinfo = shutil.which("pdfinfo")
                page_count = 1
                if pdfinfo:
                    info_rc, info = run([pdfinfo, path], timeout=12)
                    if info_rc == 0:
                        for line in info.splitlines():
                            if line.lower().startswith("pages:"):
                                try:
                                    page_count = max(1, int(line.split(":", 1)[1].strip()))
                                except ValueError:
                                    pass
                                break
                page_number = min(self._preview_page, page_count)
                output = os.path.join(temp_dir, "page")
                rc, out = run([
                    renderer, "-f", str(page_number), "-l", str(page_number),
                    "-singlefile", "-scale-to", "1100", "-png", path, output
                ], timeout=25)
                rendered = output + ".png"
                if rc != 0 or not os.path.isfile(rendered):
                    shutil.rmtree(temp_dir, ignore_errors=True)
                    message = "Could not render this PDF page. It may be damaged or password-protected."
                    GLib.idle_add(self.finish_preview, generation, None, message, file_count)
                    return
                preview_path = rendered
            elif suffix not in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"):
                message = "Preview supports PDF and common image files."
                GLib.idle_add(self.finish_preview, generation, None, message, file_count)
                return
            GLib.idle_add(self.finish_preview, generation, preview_path, message, file_count, temp_dir, locals().get("page_count", 1), locals().get("page_number", 1))

        threading.Thread(target=worker, daemon=True).start()

    def finish_preview(self, generation, preview_path, message, file_count, temp_dir=None, page_count=1, page_number=1):
        if generation != getattr(self, "_preview_generation", 0):
            if temp_dir:
                import shutil
                shutil.rmtree(temp_dir, ignore_errors=True)
            return GLib.SOURCE_REMOVE
        if message:
            self.preview_label.set_text(message)
            self.preview_picture.set_visible(False)
        else:
            try:
                texture = Gdk.Texture.new_from_filename(preview_path)
                self.preview_picture.set_paintable(texture)
                self.preview_picture.set_visible(True)
                self._preview_page_count = page_count
                self._preview_page = page_number
                is_pdf = Path(getattr(self, "_preview_source", "")).suffix.lower() == ".pdf"
                self.preview_controls.set_visible(is_pdf and page_count > 1)
                self.preview_prev.set_sensitive(page_number > 1)
                self.preview_next.set_sensitive(page_number < page_count)
                self.preview_page_label.set_text(f"Page {page_number} of {page_count}")
                note = f"Previewing selected file — {file_count} file(s) selected"
                self.preview_label.set_text(note)
                if temp_dir:
                    old_dir = getattr(self, "_preview_temp_dir", None)
                    if old_dir:
                        import shutil
                        shutil.rmtree(old_dir, ignore_errors=True)
                    self._preview_temp_dir = temp_dir
            except Exception as exc:
                self.preview_label.set_text(f"Could not load preview: {exc}")
                self.preview_picture.set_visible(False)
        return GLib.SOURCE_REMOVE

    def previous_preview_page(self, *_):
        if getattr(self, "_preview_page", 1) > 1:
            self.update_preview(self._preview_source, len(getattr(self, "files", [self._preview_source])), self._preview_page - 1)

    def next_preview_page(self, *_):
        if getattr(self, "_preview_page", 1) < getattr(self, "_preview_page_count", 1):
            self.update_preview(self._preview_source, len(getattr(self, "files", [self._preview_source])), self._preview_page + 1)

    def print_selected(self, *_):
        if not getattr(self, "files", []):
            self.status_label.set_text("Choose at least one file first.")
            return
        self.print_files(self.files)

    def selected_printer(self):
        if not hasattr(self, "printer_names") or not self.printer_names: return ""
        idx = self.printer_combo.get_selected()
        return self.printer_names[idx] if idx < len(self.printer_names) else ""

    def print_files(self, paths):
        if not self.printer_online:
            self.status_label.set_text("Printer is offline or still being checked. Printing is disabled.")
            return
        printer = self.selected_printer()
        copies = str(self.copies_spin.get_value_as_int()) if hasattr(self, "copies_spin") else "1"
        paper = ["A4","Letter","Legal","A5"][self.paper_combo.get_selected()] if hasattr(self, "paper_combo") else "A4"
        color = self.color_check.get_active() if hasattr(self, "color_check") else True
        self.settings.update(printer=printer, copies=int(copies), paper=paper, color=color)
        save_settings(self.settings)
        ok, messages = [], []
        for path in paths:
            if not os.path.isfile(path): continue
            cmd = ["lp"]
            if printer: cmd += ["-d", printer]
            cmd += ["-n", copies, "-o", f"media={paper}"]
            if not color: cmd += ["-o", "print-color-mode=monochrome"]
            cmd += [path]
            rc, out = run(cmd, timeout=30)
            messages.append(out.strip() or ("Submitted: " + os.path.basename(path) if rc == 0 else "Print failed"))
            if rc == 0: ok.append(path)
        self.status_label.set_text(f"Submitted {len(ok)} of {len(paths)} file(s). " + " ".join(messages[-2:]))
        self.refresh_queue()

    def refresh_printer(self):
        rc, out = run(["lpstat", "-p", "-d"])
        names = []
        for line in out.splitlines():
            if line.startswith("printer "):
                parts = line.split()
                if len(parts) > 1:
                    names.append(parts[1])

        self.printer_names = names

        if hasattr(self, "printer_combo"):
            current = self.settings.get("printer", "")
            options = names or ["No printers found"]
            self.printer_combo.set_model(Gtk.StringList.new(options))
            self.printer_combo.set_selected(
                names.index(current) if current in names else 0
            )

        self.check_printer_connection()
        return True

    def check_printer_connection(self):
        if self.network_check_running:
            return

        printer = self.selected_printer()
        if not printer:
            self.printer_online = False
            self.status_label.set_text("No configured printer found.")
            self.print_button.set_sensitive(False)
            return

        self.network_check_running = True
        self.status_label.set_text(f"Checking {printer} network connection…")
        self.print_button.set_sensitive(False)

        def worker():
            online = False
            message = ""

            rc, state = run(["lpstat", "-p", printer], timeout=5)
            if rc != 0:
                message = "CUPS cannot find this printer."
            elif "disabled" in state.lower():
                message = "CUPS reports that this printer is disabled."
            else:
                rc, uri_output = run(["lpstat", "-v", printer], timeout=5)
                uri = ""
                if rc == 0 and ":" in uri_output:
                    uri = uri_output.split(":", 1)[1].strip()

                try:
                    parsed = urlsplit(uri)
                    scheme = parsed.scheme.lower()
                    host = parsed.hostname

                    ports = {
                        "socket": 9100,
                        "ipp": 631,
                        "ipps": 631,
                        "http": 80,
                        "https": 443,
                        "lpd": 515,
                    }

                    if scheme in ports and host:
                        port = parsed.port or ports[scheme]
                        with socket.create_connection((host, port), timeout=2.5):
                            online = True
                        message = f"Online — {printer} is reachable at {host}:{port}."
                    elif uri:
                        message = (
                            f"CUPS sees {printer}, but direct network "
                            f"testing is not supported for {scheme or 'this'} connection."
                        )
                    else:
                        message = "Could not read the printer's CUPS device URI."

                except Exception as exc:
                    message = f"Offline — {printer} is not reachable. {exc}"

            GLib.idle_add(self.finish_printer_check, online, message)

        threading.Thread(target=worker, daemon=True).start()

    def finish_printer_check(self, online, message):
        self.network_check_running = False
        previous = self.last_printer_online
        self.last_printer_online = online
        self.printer_online = online

        if previous is False and online:
            notification = Gio.Notification.new("Printer connected")
            notification.set_body("PrintDesk can reach your printer again.")
            self.send_notification("printer-reconnected", notification)

        self.status_label.set_text(
            ("● ONLINE — " if online else "● OFFLINE — ") + message
        )

        if online:
            self.status_label.remove_css_class("error")
            self.status_label.add_css_class("success")
        else:
            self.status_label.remove_css_class("success")
            self.status_label.add_css_class("error")

        self.print_button.set_sensitive(online)
        return GLib.SOURCE_REMOVE

    def on_printer_changed(self, *_):
        if hasattr(self, "printer_names") and self.printer_names:
            self.settings["printer"] = self.selected_printer()
            save_settings(self.settings)

    def make_details_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        title = Gtk.Label(label="Printer details", xalign=0)
        title.add_css_class("page-title")
        title.set_margin_top(22)
        title.set_margin_start(20)
        page.append(title)

        card = self.card("Device information",
            "Live information reported by CUPS and, when available, the printer vendor tools.")
        self.details_text = Gtk.Label(label="Details have not been refreshed yet.", xalign=0, yalign=0)
        self.prepare_output_label(self.details_text)
        card.append(self.details_text)
        refresh = Gtk.Button(label="Refresh details")
        refresh.set_halign(Gtk.Align.START)
        refresh.connect("clicked", lambda *_: self.refresh_details())
        card.append(refresh)
        page.append(card)
        page.append(Gtk.Box(vexpand=True))
        return page

    def make_history_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        title = Gtk.Label(label="Print history", xalign=0)
        title.add_css_class("page-title")
        title.set_margin_top(22)
        title.set_margin_start(20)
        page.append(title)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.set_margin_start(20)
        refresh = Gtk.Button(label="Refresh history")
        refresh.connect("clicked", lambda *_: self.refresh_history())
        row.append(refresh)
        page.append(row)

        self.history_text = Gtk.Label(
            label="Completed jobs will appear here if CUPS retains job history.",
            xalign=0, yalign=0
        )
        self.prepare_output_label(self.history_text)
        self.history_text.set_margin_start(20)
        self.history_text.set_margin_top(12)
        page.append(self.history_text)
        page.append(Gtk.Box(vexpand=True))
        return page

    def refresh_details(self):
        printer = self.selected_printer()
        if not printer:
            self.details_text.set_text("No printer is selected.")
            return

        self.details_text.set_text("Loading printer details…")

        def worker():
            sections = []
            rc, info = run(["lpstat", "-l", "-p", printer], timeout=8)
            sections.append("CUPS STATUS\n" + (info.strip() or "No status details returned."))
            rc, uri = run(["lpstat", "-v", printer], timeout=8)
            sections.append("DEVICE URI\n" + (uri.strip() or "Device URI unavailable."))

            hp_levels = subprocess.run(
                ["sh", "-lc", "command -v hp-levels"],
                capture_output=True, text=True, timeout=4
            )
            if hp_levels.returncode == 0:
                rc, levels = run(["hp-levels", "-r"], timeout=10)
                sections.append("SUPPLIES (HPLIP, if supported)\n" +
                                (levels.strip() or "No supply information returned."))
            else:
                sections.append(
                    "SUPPLIES\nInk/toner levels are not exposed by this printer "
                    "through an installed vendor utility."
                )

            GLib.idle_add(self.details_text.set_text, "\n\n".join(sections))

        threading.Thread(target=worker, daemon=True).start()

    def refresh_history(self):
        printer = self.selected_printer()
        if not printer:
            self.history_text.set_text("No printer is selected.")
            return
        self.history_text.set_text("Loading print history…")

        def worker():
            rc, out = run(["lpstat", "-W", "completed", "-o", printer], timeout=8)
            if rc != 0:
                result = "CUPS did not return completed jobs. History retention may be disabled."
            else:
                result = out.strip() or (
                    "No completed jobs were returned. Your CUPS server may not retain history."
                )
            GLib.idle_add(self.history_text.set_text, result)

        threading.Thread(target=worker, daemon=True).start()

    def refresh_queue(self):
        rc, out = run(["lpstat", "-o"])
        self.queue_text.set_text(out.strip() or "No active print jobs.")
    def cancel_all(self, *_):
        run(["cancel", "-a"])
        self.refresh_queue()
    def refresh_all(self):
        self.refresh_printer()
        self.refresh_queue()

        if self.queue_timer:
            GLib.source_remove(self.queue_timer)
        if self.printer_timer:
            GLib.source_remove(self.printer_timer)

        self.queue_timer = GLib.timeout_add_seconds(12, self.refresh_queue)
        self.printer_timer = GLib.timeout_add_seconds(7, self.refresh_printer)
        self.details_timer = GLib.timeout_add_seconds(60, self.refresh_details)

    def on_close(self, *_):
        for timer in (self.queue_timer, self.printer_timer, self.details_timer):
            if timer:
                GLib.source_remove(timer)
        return False

    def save_appearance(self, *_):
        theme = list(PALETTES.keys())[self.theme_combo.get_selected()]
        accent = self.accent_entry.get_text().strip()
        if not (len(accent) == 7 and accent.startswith("#")):
            self.status_label.set_text("Accent must be a hex color, for example #7c6cff.")
            return
        self.settings.update(theme=theme, accent=accent)
        save_settings(self.settings)
        self.apply_css(self.window)

    def apply_css(self, window):
        theme = self.settings.get("theme", "System")
        bg, panel, fg, muted = PALETTES.get(theme, PALETTES["System"])
        accent = self.settings.get("accent", "#7c6cff")
        if bg is None:
            css = f"""
            window {{ font-family: Cantarell, Sans; }}
            .page-title {{ font-size: 25px; font-weight: 700; margin-bottom: 4px; }}
            .card {{ padding: 18px; border-radius: 14px; margin-bottom: 2px; }}
            .card-title {{ font-size: 16px; font-weight: 700; }}
            .muted {{ opacity: .72; }}
            .splash-title {{ font-size: 28px; font-weight: 800; }}
            .splash-icon {{ margin-bottom: 4px; }}
            .nav-button {{ padding: 10px; }}
            .status {{ padding: 8px; }}
            .technical-output {{ font-family: monospace; font-size: 12px; }}
            .preview-placeholder {{ min-height: 280px; border: 1px dashed alpha(currentColor, .28); border-radius: 10px; padding: 12px; }}
            button.suggested-action {{ background: {accent}; color: white; }}
            """
        else:
            css = f"""
            window, dialog {{ background: {bg}; color: {fg}; font-family: Cantarell, Sans; }}
            .sidebar {{ background: {panel}; padding: 8px; }}
            .card {{ background: {panel}; color: {fg}; padding: 18px; border-radius: 14px; border: 1px solid alpha({fg}, .08); }}
            .card-title {{ color: {fg}; font-size: 16px; font-weight: 700; }}
            .page-title {{ color: {fg}; font-size: 25px; font-weight: 700; margin-bottom: 4px; }}
            .muted {{ color: {muted}; }}
            .status {{ color: {fg}; padding: 8px; }}
            .technical-output {{ color: {fg}; font-family: monospace; font-size: 12px; }}
            .preview-placeholder {{ background: alpha({fg}, .035); border: 1px dashed alpha({fg}, .25); border-radius: 10px; padding: 12px; }}
            .splash-title {{ color: {fg}; font-size: 28px; font-weight: 800; }}
            .splash-icon {{ margin-bottom: 4px; }}
            .nav-button {{ color: {fg}; padding: 10px; background: transparent; border: 0; }}
            .nav-button:hover {{ background: alpha({accent}, .18); }}
            entry, spinbutton, dropdown, combobox, textview {{ background: {bg}; color: {fg}; }}
            button.suggested-action {{ background: {accent}; color: white; }}
            button {{ border-radius: 9px; }}
            """
        provider = Gtk.CssProvider()
        try:
            provider.load_from_data(css.encode())
            display = Gdk.Display.get_default()
            if getattr(self, "_css_provider", None) is not None:
                Gtk.StyleContext.remove_provider_for_display(display, self._css_provider)
            Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            self._css_provider = provider
        except Exception as e:
            print("CSS theme error:", e, file=sys.stderr)

def main():
    app = PrintDesk()
    return app.run(sys.argv)

if __name__ == "__main__":
    raise SystemExit(main())
