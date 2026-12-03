"""SensorTV for Windows."""
import concurrent.futures, hashlib, json, os, re, subprocess, sys, tempfile, threading, time, urllib.request, wave, webbrowser
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

APP_DIR = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
BUNDLED_VLC = os.path.join(APP_DIR, "vlc")  # shipped in the download
if os.path.isfile(os.path.join(BUNDLED_VLC, "libvlc.dll")):
    os.environ["PYTHON_VLC_LIB_PATH"] = os.path.join(BUNDLED_VLC, "libvlc.dll")
    os.environ["PYTHON_VLC_MODULE_PATH"] = BUNDLED_VLC
    os.environ["VLC_PLUGIN_PATH"] = os.path.join(BUNDLED_VLC, "plugins")
    os.add_dll_directory(BUNDLED_VLC)
PLAYER_LOG = os.path.join(tempfile.gettempdir(), "SensorTV-player.log")

try:
    import vlc  # bundled copy, otherwise an installed 64-bit VLC
except (ImportError, OSError):
    vlc = None

VERSION = 0  # set by the GitHub build
RELEASES = "https://api.github.com/repos/Agally2023/SensorTV/releases/latest"
PLAYLIST = "https://iptv-org.github.io/iptv/countries/ke.m3u"


def parse_m3u(text):
    channels, info = [], None
    for line in text.lstrip("\ufeff").splitlines():
        line = line.strip()
        if line.startswith("#EXTINF"):
            m = re.match(r'(?:[^,"]|"[^"]*")*,(.*)', line)
            group = re.search(r'group-title="([^"]*)"', line)
            info = (m.group(1).strip() if m else "", group.group(1) if group else "")
        elif line and not line.startswith("#"):
            if info is not None:
                channels.append((info[0] or line, line, info[1]))
            info = None
    return channels


def parse_options(text):
    """Per-stream VLC options a playlist declares: only user agent and referrer are accepted."""
    options, pending = {}, []
    for line in text.splitlines():
        line = line.strip()
        m = re.match(r"#EXTVLCOPT:(http-user-agent|http-referrer)=(.+)", line)
        if line.startswith("#EXTINF"):
            pending = []
        elif m:
            pending.append(f":{m.group(1)}={m.group(2)}")
        elif line and not line.startswith("#"):
            if pending:
                options[line] = tuple(pending)
            pending = []
    return options


def reachable(url, options=()):
    """Whether a web stream answers now. Other protocols cannot be checked this way, so they stay."""
    if not url.lower().startswith(("http://", "https://")):
        return True
    names = {":http-user-agent": "User-Agent", ":http-referrer": "Referer"}
    headers = {"User-Agent": "VLC/3.0"}
    for option in options:
        key, _, value = option.partition("=")
        headers[names[key]] = value
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=10) as r:
            start = r.read(512).lstrip().lower()
        return bool(start) and not start.startswith((b"<!doctype html", b"<html"))
    except Exception:
        return False


def is_football(name, group):
    return bool(re.search(r"sport|football|soccer|futbol|fifa", name + " " + group, re.I))


def uhf_frequencies():
    """UHF channels 21-48 (8 MHz raster) as (channel, Hz)."""
    return [(n, (474 + 8 * (n - 21)) * 1_000_000) for n in range(21, 49)]


def is_stream(url):
    # Only network streams from a playlist reach VLC, never options or local paths.
    return url.lower().startswith(("http://", "https://", "rtsp://", "rtmp://", "udp://", "rtp://"))


def run(args):
    p = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return (p.stdout + p.stderr).strip() or "No results."


def powershell(command):
    return run(["powershell", "-NoProfile", "-Command", command])


def parse_networks(text):
    """(name, signal) pairs from English `netsh wlan show networks mode=bssid` output."""
    found, name = {}, None
    for line in text.splitlines():
        key, _, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if re.fullmatch(r"SSID \d+", key):
            name = value or None
            if name:
                found.setdefault(name, "")
        elif key == "Signal" and name and not found[name]:
            found[name] = value
    return list(found.items())


def parse_profiles(text):
    return re.findall(r"(?:All|Current) User Profile\s*:\s*(.+?)\s*$", text, re.M)


def probe(hz):
    """Runs in its own process, so a stuck tuner driver cannot freeze the app. Exit 0 means signal."""
    code = 2
    try:
        engine = vlc.Instance("--quiet", "--vout=dummy", "--aout=dummy")
        player = engine.media_player_new()
        player.set_media(engine.media_new(f"dvb-t2://frequency={hz}", ":dvb-bandwidth=8"))
        player.play()
        end = time.time() + 15
        code = 1
        while time.time() < end:
            if player.get_time() > 0:
                code = 0
                break
            time.sleep(0.2)
    finally:
        os._exit(code)  # skip VLC teardown, which can hang


def self_command(*args):
    base = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.abspath(__file__)]
    return [*base, *args]


def kill_tree(process):
    if sys.platform == "win32":
        run(["taskkill", "/T", "/F", "/PID", str(process.pid)])
    else:
        process.kill()


def find_vlc():
    folders = [BUNDLED_VLC] + [os.path.join(os.environ[v], "VideoLAN", "VLC")
                               for v in ("ProgramFiles", "ProgramFiles(x86)") if v in os.environ]
    return next((p for p in (os.path.join(f, "vlc.exe") for f in folders) if os.path.isfile(p)), None)


def newer_release(data):
    """(build number, asset) if the GitHub release is newer than this build, else None."""
    m = re.fullmatch(r"build-(\d+)", data.get("tag_name", ""))
    asset = next((a for a in data.get("assets", []) if a.get("name") == "SensorTV-windows.zip"), None)
    if m and asset and int(m.group(1)) > VERSION:
        return int(m.group(1)), asset


BG, PANEL, CARD, FG, MUTED, ACCENT = "#0b1020", "#121a30", "#1b2540", "#eef2ff", "#93a0c3", "#4f7cff"
STORE = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "SensorTV.json")
OFFICIAL = (("FIFA+ on DAZN (free content)", "https://www.dazn.com"),
            ("FIFA official site", "https://www.fifa.com"),
            ("SuperSport (subscription via DStv)", "https://supersport.com"),
            ("DStv Stream (subscription)", "https://www.dstv.com"))


def button(parent, text, command, primary=False):
    return tk.Button(parent, text=text, command=command, bg=ACCENT if primary else CARD, fg=FG,
                     activebackground=ACCENT, activeforeground=FG, relief="flat", bd=0,
                     padx=12, pady=7, cursor="hand2", font=("Segoe UI", 10))


def label(parent, text, size=10, color=FG):
    widget = tk.Label(parent, text=text, bg=parent["bg"], fg=color, justify="left", anchor="w",
                      font=("Segoe UI", size, "bold" if size > 12 else "normal"))
    widget.bind("<Configure>", lambda e: widget.configure(wraplength=max(e.width - 8, 100)))
    return widget


def entry(parent, variable):
    return tk.Entry(parent, textvariable=variable, bg=CARD, fg=FG, insertbackground=FG, relief="flat",
                    font=("Segoe UI", 10))


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("SensorTV")
        scale = max(self.winfo_fpixels("1i") / 96, 1)
        self.geometry(f"{min(int(1200 * scale), self.winfo_screenwidth())}x{min(int(720 * scale), self.winfo_screenheight() - 80)}")
        self.minsize(980, 600)
        self.configure(bg=BG)
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground=CARD, background=CARD, foreground=FG, arrowcolor=FG)
        style.map("TCombobox", fieldbackground=[("readonly", CARD)], foreground=[("readonly", FG)])
        try:
            with open(STORE, encoding="utf-8") as fh:
                self.favorites = [tuple(c) for c in json.load(fh)]
        except (OSError, ValueError, TypeError):
            self.favorites = []
        self.channels, self.shown, self.current = [], [], None
        self.stream_options, self.retries, self.token_play = {}, 0, None
        self.scanning, self.full, self.probing = False, False, None

        self.sidebar = tk.Frame(self, bg=PANEL, width=170)
        self.sidebar.pack(side="left", fill="y")
        label(self.sidebar, "  SensorTV", 16).pack(fill="x", pady=18)
        self.page_area = tk.Frame(self, bg=BG, width=int(410 * scale))
        self.page_area.pack(side="left", fill="y")
        self.page_area.pack_propagate(False)
        self.player_area = tk.Frame(self, bg=BG)
        self.player_area.pack(side="left", fill="both", expand=True)
        self.build_player()

        self.pages, self.nav = {}, {}
        for title, build in (("Live TV", self.live_tv), ("Football", self.football),
                             ("Broadcast TV", self.broadcast), ("Radio", self.radio), ("WiFi", self.wifi),
                             ("Devices", self.devices), ("Camera", self.camera),
                             ("Update", self.update_tab)):
            page = tk.Frame(self.page_area, bg=BG, padx=14, pady=14)
            label(page, title, 18).pack(fill="x", pady=(0, 10))
            build(page)
            self.pages[title] = page
            self.nav[title] = button(self.sidebar, title, lambda t=title: self.show(t))
            self.nav[title].pack(fill="x", padx=10, pady=2)
        self.show("Live TV")
        self.bind("<Escape>", lambda e: self.full and self.fullscreen())
        self.protocol("WM_DELETE_WINDOW", self.close)

    def show(self, title):
        for name, page in self.pages.items():
            page.pack_forget()
            self.nav[name].configure(bg=ACCENT if name == title else CARD)
        self.pages[title].pack(fill="both", expand=True)

    # ---- built-in player ----
    def build_player(self):
        f = self.player_area
        self.now = label(f, "Nothing playing", 14)
        self.now.pack(fill="x", padx=12, pady=(14, 8))
        self.controls = tk.Frame(f, bg=BG)
        self.controls.pack(side="bottom", fill="x", padx=12, pady=12)
        self.video = tk.Frame(f, bg="black")
        self.video.pack(fill="both", expand=True, padx=12)
        self.engine = self.player = None
        if vlc:
            self.engine = vlc.Instance("--no-video-title-show", "--avcodec-hw=none", "--verbose=1",
                                       "--file-logging", f"--logfile={PLAYER_LOG}")
        if self.engine:
            self.player = self.engine.media_player_new()
            self.player.video_set_mouse_input(False)
            self.player.video_set_key_input(False)
        else:
            label(self.video, "The player could not start.\nExtract the whole zip, keeping the vlc folder\nbeside SensorTV.exe, then restart.", 12).place(relx=.5, rely=.5, anchor="center")
        row = tk.Frame(self.controls, bg=BG)
        row.pack(fill="x")
        for text, action, primary in (("Previous", lambda: self.step(-1), False), ("Play / Pause", self.pause, True),
                                      ("Stop", self.stop, False), ("Next", lambda: self.step(1), False),
                                      ("Mute", self.mute, False), ("Full screen", self.fullscreen, False)):
            button(row, text, action, primary).pack(side="left", padx=(0, 5))
        extra = tk.Frame(self.controls, bg=BG)
        extra.pack(fill="x", pady=(6, 0))
        button(extra, "Open in VLC window", self.external).pack(side="left", padx=(0, 5))
        button(extra, "Player log", self.show_log).pack(side="left")
        volume = tk.Scale(self.controls, from_=0, to=100, orient="horizontal", label="Volume", bg=BG, fg=FG,
                          troughcolor=CARD, highlightthickness=0,
                          command=lambda v: self.player and self.player.audio_set_volume(int(float(v))))
        volume.set(80)
        volume.pack(fill="x", pady=(8, 0))
        self.volume = volume

    def start(self, url, options=()):
        if not self.player:
            messagebox.showerror("SensorTV", "Install 64-bit VLC from videolan.org, then restart SensorTV.")
            return False
        self.update_idletasks()
        if sys.platform == "win32":
            self.player.set_hwnd(self.video.winfo_id())
        self.player.set_media(self.engine.media_new(url, *options))
        self.player.play()
        self.after(500, lambda: self.player.audio_set_volume(int(self.volume.get())))
        return True

    def external(self):
        if not self.current:
            messagebox.showinfo("SensorTV", "Choose a channel first.")
            return
        name, url = self.current[0], self.current[1]
        path = find_vlc()
        if not path:
            messagebox.showerror("SensorTV", "VLC was not found. Extract the whole zip again.")
            return
        self.stop()  # a tuner can only be used by one player
        options = (":dvb-bandwidth=8",) if url.startswith("dvb-t2://") else self.stream_options.get(url, ())
        subprocess.Popen([path, url, *options])
        self.now.configure(text=f"{name}: opened in VLC")

    def show_log(self):
        try:
            with open(PLAYER_LOG, encoding="utf-8", errors="replace") as fh:
                text = fh.read()[-6000:]
        except OSError:
            text = "No log yet. Play a channel first."
        window = tk.Toplevel(self)
        window.title("Player log")
        box = tk.Text(window, bg=PANEL, fg=FG, wrap="word")
        box.insert("end", text or "The log is empty.")
        box.pack(fill="both", expand=True)

    def cancel_scan(self):
        self.token_play = None  # ends pending reconnects
        self.scanning = False
        if self.probing:
            process, self.probing = self.probing, None
            kill_tree(process)

    def play(self, channel):
        self.cancel_scan()
        self.current = channel
        url = channel[1]
        if url.startswith("dvb-t2://"):
            options = (":dvb-bandwidth=8", ":live-caching=2000")
        else:
            options = (":network-caching=5000", ":http-reconnect", *self.stream_options.get(url, ()))
        self.retries = 0
        if self.start(url, options):
            self.now.configure(text=channel[0])
            self.token_play = token = object()
            self.after(8000, lambda: self.check(channel, options, token))

    def check(self, channel, options, token):
        if token is not self.token_play or self.current != channel:
            return
        if str(self.player.get_state()) not in ("State.Error", "State.Ended"):
            self.after(3000, lambda: self.check(channel, options, token))
        elif self.retries < 2:
            self.retries += 1
            self.now.configure(text=f"{channel[0]}: reconnecting ({self.retries} of 2)")
            self.start(channel[1], options)
            self.after(8000, lambda: self.check(channel, options, token))
        else:
            self.now.configure(text=f"{channel[0]}: stream unavailable")

    def pause(self):
        if self.player and self.current:
            if str(self.player.get_state()) in ("State.Playing", "State.Paused"):
                self.player.pause()
            else:
                self.play(self.current)

    def stop(self):
        self.cancel_scan()
        if self.player:
            self.player.stop()

    def step(self, delta):
        if self.shown:
            urls = [c[1] for c in self.shown]
            i = urls.index(self.current[1]) + delta if self.current and self.current[1] in urls else 0
            self.play(self.shown[i % len(self.shown)])

    def mute(self):
        if self.player:
            self.player.audio_toggle_mute()

    def fullscreen(self):
        self.full = not self.full
        if self.full:
            self.sidebar.pack_forget()
            self.page_area.pack_forget()
        else:
            self.sidebar.pack(side="left", fill="y", before=self.player_area)
            self.page_area.pack(side="left", fill="y", before=self.player_area)
        self.attributes("-fullscreen", self.full)

    def close(self):
        self.stop()
        self.destroy()

    # ---- pages ----
    def channel_list(self, f):
        box = tk.Listbox(f, bg=PANEL, fg=FG, selectbackground=ACCENT, relief="flat", highlightthickness=0,
                         font=("Segoe UI", 11), activestyle="none")
        items = []
        def fill(channels):
            items[:] = channels
            box.delete(0, "end")
            for c in channels:
                box.insert("end", "  " + c[0])
        def selected():
            return items[box.curselection()[0]] if box.curselection() else None
        def play(_=None):
            if selected():
                self.shown = list(items)
                self.play(selected())
        box.bind("<Double-Button-1>", play)
        box.bind("<Return>", play)
        return box, fill, selected, play

    def live_tv(self, f):
        source, search, group = tk.StringVar(value=PLAYLIST), tk.StringVar(), tk.StringVar(value="All groups")
        label(f, "Playlist address or file (M3U / M3U8)", color=MUTED).pack(fill="x")
        entry(f, source).pack(fill="x", ipady=5)
        top = tk.Frame(f, bg=BG); top.pack(fill="x", pady=6)
        label(f, "Search", color=MUTED).pack(fill="x")
        entry(f, search).pack(fill="x", ipady=5)
        groups = ttk.Combobox(f, textvariable=group, state="readonly", values=["All groups"])
        groups.pack(fill="x", pady=6)
        bottom = tk.Frame(f, bg=BG); bottom.pack(side="bottom", fill="x", pady=(8, 0))
        box, fill, selected, play = self.channel_list(f)
        box.pack(fill="both", expand=True)
        def refresh(*_):
            pool = self.favorites if group.get() == "Favorites" else self.channels
            fill([c for c in pool if search.get().lower() in c[0].lower()
                  and group.get() in ("All groups", "Favorites", c[2])])
        def load():
            where = source.get().strip()
            def read():
                if where.lower().startswith(("http://", "https://")):
                    with urllib.request.urlopen(where, timeout=20) as r:
                        text = r.read().decode("utf-8", "replace")
                else:
                    with open(where, encoding="utf-8", errors="replace") as fh:
                        text = fh.read()
                return parse_m3u(text), parse_options(text)
            def done(result):
                found, self.stream_options = result
                self.channels = [c for c in found if is_stream(c[1])]
                groups["values"] = ["All groups", "Favorites", *sorted({c[2] for c in self.channels if c[2]})]
                group.set("All groups")
                refresh()
                self.refresh_football()
                if not self.channels:
                    messagebox.showinfo("SensorTV", "No channels found.")
            self.background(read, done)
        def browse():
            path = filedialog.askopenfilename(filetypes=[("Playlists", "*.m3u *.m3u8"), ("All", "*.*")])
            if path:
                source.set(path)
                load()
        def favorite():
            c = selected()
            if c:
                if c in self.favorites:
                    self.favorites.remove(c)
                else:
                    self.favorites.append(c)
                try:
                    with open(STORE, "w", encoding="utf-8") as fh:
                        json.dump(self.favorites, fh)
                except OSError as e:
                    messagebox.showerror("SensorTV", str(e))
                refresh()
        button(top, "Load channels", load, True).pack(side="left")
        button(top, "Open file", browse).pack(side="left", padx=5)
        def find_working():
            pool, options = list(self.channels), dict(self.stream_options)
            if not pool or str(working["state"]) == "disabled":
                return
            working.configure(state="disabled", text="Checking...")
            def test():
                with concurrent.futures.ThreadPoolExecutor(16) as workers:
                    ok = workers.map(lambda c: reachable(c[1], options.get(c[1], ())), pool)
                    return [c for c, good in zip(pool, ok) if good]
            def done(good):
                working.configure(state="normal", text="Show working only")
                if pool != self.channels:
                    return  # another playlist was loaded meanwhile
                self.channels = good
                group.set("All groups")
                refresh()
                self.refresh_football()
                messagebox.showinfo("SensorTV", f"{len(good)} of {len(pool)} channels answered. "
                                                "Press Load channels to restore the full list.")
            self.background(test, done)
        working = button(top, "Show working only", find_working)
        working.pack(side="left")
        button(bottom, "Play", play, True).pack(side="left")
        button(bottom, "Add / remove favorite", favorite).pack(side="left", padx=5)
        search.trace_add("write", refresh)
        groups.bind("<<ComboboxSelected>>", refresh)

    def football(self, f):
        label(f, "Official services (open in your browser)", color=MUTED).pack(fill="x")
        for name, url in OFFICIAL:
            button(f, name, lambda u=url: webbrowser.open(u)).pack(fill="x", pady=3)
        label(f, "Sports channels in your loaded playlist", color=MUTED).pack(fill="x", pady=(12, 4))
        box, fill, _, play = self.channel_list(f)
        button(f, "Play", play, True).pack(side="bottom", anchor="w", pady=(8, 0))
        box.pack(fill="both", expand=True)
        self.refresh_football = lambda: fill([c for c in self.channels if is_football(c[0], c[2])])

    def broadcast(self, f):
        label(f, "Scans UHF channels 21-48. Needs a USB DVB-T2 tuner with Windows drivers and an antenna. "
                 "The laptop's WiFi or Bluetooth cannot receive TV. Experimental.", color=MUTED).pack(fill="x")
        row = tk.Frame(f, bg=BG); row.pack(fill="x", pady=8)
        status = label(f, "Press Auto scan.")
        status.pack(fill="x", pady=(0, 6))
        box, fill, selected, play = self.channel_list(f)
        button(f, "Play selected", play, True).pack(side="bottom", anchor="w", pady=(8, 0))
        box.pack(fill="both", expand=True)
        rows = []
        def put(i, number, hz, state):
            keep = box.curselection()
            rows[i] = (f"Channel {number}  {hz // 1_000_000} MHz  -  {state}", f"dvb-t2://frequency={hz}", "")
            fill(rows)
            for k in keep:
                box.selection_set(k)
        def scan():
            if self.scanning:
                return
            if not vlc:
                messagebox.showerror("SensorTV", "Install 64-bit VLC from videolan.org first.")
                return
            self.stop()
            frequencies = uhf_frequencies()
            rows[:] = [(f"Channel {n}  {hz // 1_000_000} MHz  -  waiting", f"dvb-t2://frequency={hz}", "")
                       for n, hz in frequencies]
            fill(rows)
            self.scanning = True
            token = self.token = object()
            found = []
            def next_one(i):
                if token is not self.token:
                    return
                if not self.scanning:
                    status.configure(text=f"Scan stopped. {len(found)} with signal.")
                    return
                if i == len(frequencies):
                    self.scanning = False
                    rows.sort(key=lambda r: not r[0].endswith("SIGNAL"))
                    fill(rows)
                    box.see(0)
                    status.configure(text=f"Scan finished. {len(found)} with signal." if found else
                                     "No signal found. Check that a DVB-T2 tuner and antenna are connected.")
                    return
                number, hz = frequencies[i]
                put(i, number, hz, "checking...")
                box.see(i)
                status.configure(text=f"Checking {i + 1} of {len(frequencies)}. {len(found)} with signal. "
                                      "You can select any row to try it.")
                process = self.probing = subprocess.Popen(self_command("--probe", str(hz)))
                deadline = time.time() + 35
                def poll():
                    if token is not self.token:
                        return
                    code = process.poll()
                    if self.scanning and code is None and time.time() < deadline:
                        self.after(200, poll)
                        return
                    if code is None and self.probing is process:
                        kill_tree(process)
                    self.probing = None
                    if code == 0:
                        found.append(hz)
                    state = "SIGNAL" if code == 0 else "no signal" if code == 1 else "not checked" if not self.scanning else "tuner not responding"
                    put(i, number, hz, state)
                    next_one(i + 1)
                poll()
            next_one(0)
        self.scan = scan
        self.scan_rows = rows
        button(row, "Auto scan", scan, True).pack(side="left")
        button(row, "Stop scan", self.stop).pack(side="left", padx=5)

    def radio(self, f):
        label(f, "FM and other radio need an RTL-SDR dongle and software such as SDR++. "
                 "Internet radio playlists work in Live TV.", color=MUTED).pack(fill="x")
        def launch():
            path = filedialog.askopenfilename(title="Select your SDR program", filetypes=[("Programs", "*.exe")])
            if path:
                subprocess.Popen([path], cwd=os.path.dirname(path))
        button(f, "Open SDR program", launch, True).pack(anchor="w", pady=10)

    def background(self, work, done):
        result = {}
        def job():
            try:
                result["value"] = work()
            except Exception as e:
                result["error"] = e
        t = threading.Thread(target=job, daemon=True)
        t.start()
        def poll():
            if t.is_alive():
                self.after(100, poll)
            elif "error" in result:
                messagebox.showerror("SensorTV", str(result["error"]))
            else:
                done(result["value"])
        poll()

    def output(self, frame):
        box = tk.Text(frame, wrap="none", bg=PANEL, fg=FG, relief="flat", width=40)
        def show(value):
            box.delete("1.0", "end")
            box.insert("end", value)
        return box, show

    def picker(self, f):
        box = tk.Listbox(f, bg=PANEL, fg=FG, selectbackground=ACCENT, relief="flat", highlightthickness=0,
                         font=("Segoe UI", 10), activestyle="none", exportselection=False)
        def fill(lines):
            box.delete(0, "end")
            for line in lines:
                box.insert("end", line)
        return box, fill

    def wifi(self, f):
        status = label(f, "Scan, select a network, then Connect.", color=MUTED)
        box, fill = self.picker(f)
        names = []
        def scan(args, parse, empty):
            names.clear()
            fill([])
            status.configure(text="Scanning...")
            def done(text):
                found = parse(text)
                names[:] = [n for n, _ in found]
                fill([f"{n}   {extra}" for n, extra in found])
                status.configure(text=f"{len(found)} networks." if found else empty + "\n" + text[:300])
            self.background(lambda: run(["netsh", "wlan", *args]), done)
        def connect():
            if not box.curselection():
                return
            name = names[box.curselection()[0]]
            self.background(lambda: run(["netsh", "wlan", "connect", f"name={name}"]),
                            lambda text: status.configure(text=text[:300]))
        button(f, "Scan nearby networks", lambda: scan(["show", "networks", "mode=bssid"], parse_networks,
               "No networks listed. Check that WiFi and Location are on."), True).pack(fill="x", pady=2)
        button(f, "Show saved networks", lambda: scan(["show", "profiles"],
               lambda t: [(n, "saved") for n in parse_profiles(t)], "No saved networks listed.")).pack(fill="x", pady=2)
        status.pack(fill="x", pady=4)
        button(f, "Add a new network", lambda: os.startfile("ms-settings:network-wifi")).pack(side="bottom", fill="x", pady=2)
        button(f, "Connect to selected (saved only)", connect, True).pack(side="bottom", fill="x", pady=2)
        box.pack(fill="both", expand=True)

    def devices(self, f):
        status = label(f, "Scan to list devices.", color=MUTED)
        box, fill = self.picker(f)
        def listing(kind):
            fill([])
            status.configure(text="Scanning...")
            def done(text):
                lines = [l.strip() for l in text.splitlines() if l.strip()]
                fill(lines)
                status.configure(text=f"{len(lines)} entries.")
            self.background(lambda: powershell(
                f"Get-PnpDevice -PresentOnly -Class {kind} | ForEach-Object {{ \"$($_.FriendlyName)  [$($_.Status)]\" }}"), done)
        button(f, "Scan Bluetooth", lambda: listing("Bluetooth"), True).pack(fill="x", pady=2)
        button(f, "Scan USB and tuners", lambda: listing("USB,Media")).pack(fill="x", pady=2)
        status.pack(fill="x", pady=4)
        button(f, "Pair or connect in Windows", lambda: os.startfile("ms-settings:bluetooth")).pack(side="bottom", fill="x", pady=2)
        box.pack(fill="both", expand=True)

    def update_tab(self, f):
        label(f, f"Installed build: {VERSION}", color=MUTED).pack(fill="x")
        status = label(f, "Updates come from github.com/Agally2023/SensorTV.")
        status.pack(fill="x", pady=8)
        latest = []
        def fetch(url):
            return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "SensorTV"}), timeout=60)
        def check():
            status.configure(text="Checking GitHub...")
            def read():
                try:
                    with fetch(RELEASES) as r:
                        return newer_release(json.load(r))
                except (OSError, ValueError) as e:
                    return str(e)
            def done(result):
                latest.clear()
                if isinstance(result, str):
                    status.configure(text=f"Could not check: {result}")
                elif result:
                    latest.append(result)
                    status.configure(text=f"Build {result[0]} is available.")
                else:
                    status.configure(text="You have the latest build.")
            self.background(read, done)
        def download():
            if not latest:
                status.configure(text="Check for updates first.")
                return
            number, asset = latest[0]
            status.configure(text="Downloading...")
            def save():
                try:
                    with fetch(asset["browser_download_url"]) as r:
                        data = r.read()
                    digest = asset.get("digest") or ""
                    if len(data) != asset["size"] or (digest.startswith("sha256:")
                            and hashlib.sha256(data).hexdigest() != digest[7:]):
                        return "Download was incomplete or altered. Nothing saved."
                    folder = os.path.join(os.path.expanduser("~"), "Downloads")
                    os.makedirs(folder, exist_ok=True)
                    path = os.path.join(folder, f"SensorTV-build-{number}.zip")
                    with open(path, "wb") as fh:
                        fh.write(data)
                    return f"Saved to {path}. Close this app, extract the zip and run SensorTV.exe."
                except OSError as e:
                    return f"Download failed: {e}"
            self.background(save, lambda text: status.configure(text=text))
        button(f, "Check for updates", check, True).pack(fill="x", pady=2)
        button(f, "Download update", download).pack(fill="x", pady=2)
        button(f, "Open GitHub releases",
               lambda: webbrowser.open("https://github.com/Agally2023/SensorTV/releases")).pack(fill="x", pady=2)

    def camera(self, f):
        label(f, "Webcam motion detection. Press Q in the video window to stop.", color=MUTED).pack(fill="x")
        level = tk.Scale(f, from_=0, to=100, orient="horizontal", label="Sensitivity", bg=BG, fg=FG,
                         troughcolor=CARD, highlightthickness=0)
        level.set(50)
        level.pack(fill="x", pady=10)
        def start():
            subprocess.Popen(self_command("--camera", str(level.get())))
        button(f, "Start camera", start, True).pack(anchor="w")


def camera_window(sensitivity):
    import cv2
    cap = cv2.VideoCapture(0)
    previous, title = None, "SensorTV camera (Q to stop)"
    while True:
        ok, frame = cap.read()
        if not ok:
            root = tk.Tk(); root.withdraw()
            messagebox.showerror("SensorTV", "Cannot read from the webcam.")
            break
        grey = cv2.GaussianBlur(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (5, 5), 0)
        if previous is not None:
            score = (cv2.absdiff(grey, previous) > 25).mean() * 100
            moving = score > 0.5 + (100 - sensitivity) * 0.2
            cv2.putText(frame, f"{'MOTION' if moving else 'Still'} {score:.1f}%", (10, 30),
                        cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 255) if moving else (0, 255, 0), 2)
        previous = grey
        cv2.imshow(title, frame)
        if cv2.waitKey(30) & 0xFF == ord("q") or cv2.getWindowProperty(title, cv2.WND_PROP_VISIBLE) < 1:
            break
    cap.release()
    cv2.destroyAllWindows()


def selftest():
    sample = '#EXTM3U\n#EXTINF:-1 group-title="a,b",One\nhttp://x/1\n#EXTINF:-1,Two\n#X\nhttp://x/2\n'
    assert parse_m3u(sample) == [("One", "http://x/1", "a,b"), ("Two", "http://x/2", "")]
    assert is_stream("HTTPS://x") and not is_stream("--intf=dummy") and not is_stream("C:\\a.exe")
    assert parse_options("#EXTINF:-1,A\n#EXTVLCOPT:http-user-agent=X\n#EXTVLCOPT:sout=bad\nhttp://a") == {"http://a": (":http-user-agent=X",)}
    assert not reachable("http://127.0.0.1:9/none") and reachable("udp://x")
    assert is_football("X", "Sports") and not is_football("News", "")
    assert uhf_frequencies()[0] == (21, 474_000_000) and uhf_frequencies()[-1] == (48, 690_000_000)
    import cv2  # confirms the camera library is bundled
    app = App()
    app.update()
    assert app.player, "built-in player did not start"
    for title in app.pages:
        app.show(title)
        app.update()
    app.fullscreen(); app.update(); app.fullscreen(); app.update()
    assert parse_networks("SSID 1 : Home\n  BSSID 1 : aa:bb\n   Signal : 80%\n") == [("Home", "80%")]
    assert parse_profiles("    All User Profile     : Home\n") == ["Home"]
    assert newer_release({"tag_name": "build-999999", "assets": [{"name": "SensorTV-windows.zip"}]})
    assert newer_release({"tag_name": "build-0", "assets": []}) is None
    # No tuner here: the scan must move on, keep the window responsive, and stop cleanly.
    app.scan()
    assert len(app.scan_rows) == 28
    end, longest = time.time() + 120, 0
    while time.time() < end and "waiting" in app.scan_rows[1][0] + app.scan_rows[2][0] or "checking" in app.scan_rows[1][0]:
        started = time.time(); app.update(); longest = max(longest, time.time() - started)
        assert time.time() < end, "scan did not advance"
        time.sleep(0.05)
    assert longest < 5, f"window froze for {longest:.1f}s"
    print([r[0] for r in app.scan_rows[:3]])
    app.stop(); app.update()
    path = os.path.join(tempfile.mkdtemp(), "tone.wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(bytes(160000))
    app.engine = vlc.Instance("--quiet", "--aout=dummy")
    app.player = app.engine.media_player_new()
    assert app.start(path)
    end = time.time() + 20
    while time.time() < end and app.player.get_time() <= 0:
        app.update(); time.sleep(0.1)
    assert app.player.get_time() > 0, "playback did not advance"
    app.close()
    video_test()


def video_test():
    """Plays a real video over HTTP in the embedded player, using only the bundled VLC."""
    import functools, http.server, cv2, numpy
    assert os.environ.get("PYTHON_VLC_LIB_PATH") and find_vlc().startswith(BUNDLED_VLC)
    folder = tempfile.mkdtemp()
    writer = cv2.VideoWriter(os.path.join(folder, "v.avi"), cv2.VideoWriter_fourcc(*"MJPG"), 25, (320, 240))
    for i in range(500):
        writer.write(numpy.full((240, 320, 3), i % 255, numpy.uint8))
    writer.release()
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=folder))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    app = App(); app.update()
    app.play(("Test", f"http://127.0.0.1:{server.server_port}/v.avi", ""))
    end = time.time() + 30
    while time.time() < end and not (app.player.has_vout() and app.player.get_time() > 1000):
        app.update(); time.sleep(0.05)
    assert app.player.has_vout() and app.player.get_time() > 1000, "no video in the embedded player"
    app.close()
    server.shutdown()


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--probe" in sys.argv:
        probe(int(sys.argv[-1]))
    elif "--camera" in sys.argv:
        camera_window(float(sys.argv[-1]))
    else:
        App().mainloop()
