"""SensorTV for Windows."""
import json, os, re, subprocess, sys, tempfile, threading, time, urllib.request, wave, webbrowser
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

try:
    import vlc  # needs 64-bit VLC installed
except (ImportError, OSError):
    vlc = None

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
    return tk.Label(parent, text=text, bg=parent["bg"], fg=color, justify="left", anchor="w",
                    wraplength=370, font=("Segoe UI", size, "bold" if size > 12 else "normal"))


def entry(parent, variable):
    return tk.Entry(parent, textvariable=variable, bg=CARD, fg=FG, insertbackground=FG, relief="flat",
                    font=("Segoe UI", 10))


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("SensorTV")
        self.geometry("1200x720")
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
        self.scanning, self.found, self.full = False, [], False

        self.sidebar = tk.Frame(self, bg=PANEL, width=170)
        self.sidebar.pack(side="left", fill="y")
        label(self.sidebar, "  SensorTV", 16).pack(fill="x", pady=18)
        self.page_area = tk.Frame(self, bg=BG, width=410)
        self.page_area.pack(side="left", fill="y")
        self.page_area.pack_propagate(False)
        self.player_area = tk.Frame(self, bg=BG)
        self.player_area.pack(side="left", fill="both", expand=True)
        self.build_player()

        self.pages, self.nav = {}, {}
        for title, build in (("Live TV", self.live_tv), ("Football", self.football),
                             ("Broadcast TV", self.broadcast), ("Radio", self.radio), ("WiFi", self.wifi),
                             ("Devices", self.devices), ("Camera", self.camera)):
            page = tk.Frame(self.page_area, bg=BG, padx=14, pady=14)
            label(page, title, 18).pack(fill="x", pady=(0, 10))
            build(page)
            self.pages[title] = page
            self.nav[title] = button(self.sidebar, title, lambda t=title: self.show(t))
            self.nav[title].pack(fill="x", padx=10, pady=3)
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
            self.engine = vlc.Instance("--quiet", "--no-video-title-show")
        if self.engine:
            self.player = self.engine.media_player_new()
            self.player.video_set_mouse_input(False)
            self.player.video_set_key_input(False)
        else:
            label(self.video, "Install 64-bit VLC from videolan.org,\nthen restart SensorTV.", 12).place(relx=.5, rely=.5, anchor="center")
        row = tk.Frame(self.controls, bg=BG)
        row.pack(fill="x")
        for text, action, primary in (("Previous", lambda: self.step(-1), False), ("Play / Pause", self.pause, True),
                                      ("Stop", self.stop, False), ("Next", lambda: self.step(1), False),
                                      ("Mute", self.mute, False), ("Full screen", self.fullscreen, False)):
            button(row, text, action, primary).pack(side="left", padx=(0, 5))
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

    def play(self, channel):
        self.scanning = False
        self.current = channel
        url = channel[1]
        options = (":dvb-bandwidth=8",) if url.startswith("dvb-t2://") else ()
        if self.start(url, options):
            self.now.configure(text=channel[0])
            self.after(12000, lambda: self.check(channel))

    def check(self, channel):
        if self.current == channel and str(self.player.get_state()) in ("State.Error", "State.Ended"):
            self.now.configure(text=f"{channel[0]}: stream unavailable")

    def pause(self):
        if self.player and self.current:
            if str(self.player.get_state()) in ("State.Playing", "State.Paused"):
                self.player.pause()
            else:
                self.play(self.current)

    def stop(self):
        self.scanning = False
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
                        return parse_m3u(r.read().decode("utf-8", "replace"))
                with open(where, encoding="utf-8", errors="replace") as fh:
                    return parse_m3u(fh.read())
            def done(found):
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
        label(f, "Scans UHF channels 21-48 automatically. Needs a USB DVB-T2 tuner with Windows drivers "
                 "and an antenna. Experimental.", color=MUTED).pack(fill="x")
        row = tk.Frame(f, bg=BG); row.pack(fill="x", pady=8)
        status = label(f, "Not scanned yet.")
        status.pack(fill="x", pady=(0, 6))
        box, fill, _, play = self.channel_list(f)
        button(f, "Play", play, True).pack(side="bottom", anchor="w", pady=(8, 0))
        box.pack(fill="both", expand=True)
        def scan():
            if self.scanning:
                return
            self.found, self.current = [], None
            fill([])
            queue = uhf_frequencies()
            self.scanning = True
            token = self.token = object()
            def next_one():
                if not self.scanning or token is not self.token:
                    if token is self.token:
                        status.configure(text=f"Scan stopped. {len(self.found)} found.")
                    return
                if not queue:
                    self.stop()
                    status.configure(text=f"Scan finished. {len(self.found)} found.")
                    return
                number, hz = queue.pop(0)
                status.configure(text=f"Checking channel {number} ({hz // 1_000_000} MHz)...")
                if not self.start(f"dvb-t2://frequency={hz}", (":dvb-bandwidth=8",)):
                    self.scanning = False
                    return
                def result():
                    if self.scanning and token is self.token and self.player.get_time() > 0:
                        self.found.append((f"Channel {number} ({hz // 1_000_000} MHz)", f"dvb-t2://frequency={hz}", ""))
                        fill(self.found)
                    next_one()
                self.after(7000, result)
            next_one()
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

    def wifi(self, f):
        box, show = self.output(f)
        name = tk.StringVar()
        def command(*args):
            self.background(lambda: run(["netsh", "wlan", *args]), show)
        button(f, "Nearby networks", lambda: command("show", "networks", "mode=bssid"), True).pack(fill="x", pady=2)
        button(f, "Saved networks", lambda: command("show", "profiles")).pack(fill="x", pady=2)
        label(f, "Saved network name", color=MUTED).pack(fill="x")
        entry(f, name).pack(fill="x", ipady=5)
        button(f, "Connect", lambda: name.get() and command("connect", f"name={name.get()}")).pack(fill="x", pady=2)
        button(f, "Add a new network", lambda: os.startfile("ms-settings:network-wifi")).pack(fill="x", pady=2)
        box.pack(fill="both", expand=True, pady=5)

    def devices(self, f):
        box, show = self.output(f)
        row = tk.Frame(f, bg=BG)
        row.pack(fill="x")
        def listing(kind):
            self.background(lambda: powershell(
                f"Get-PnpDevice -PresentOnly -Class {kind} | Format-Table Status,FriendlyName -AutoSize | Out-String -Width 200"), show)
        button(row, "Bluetooth", lambda: listing("Bluetooth"), True).pack(side="left")
        button(row, "USB and tuners", lambda: listing("USB,Media")).pack(side="left", padx=5)
        button(row, "Pair", lambda: os.startfile("ms-settings:bluetooth")).pack(side="left")
        box.pack(fill="both", expand=True, pady=5)

    def camera(self, f):
        label(f, "Webcam motion detection. Press Q in the video window to stop.", color=MUTED).pack(fill="x")
        level = tk.Scale(f, from_=0, to=100, orient="horizontal", label="Sensitivity", bg=BG, fg=FG,
                         troughcolor=CARD, highlightthickness=0)
        level.set(50)
        level.pack(fill="x", pady=10)
        def start():
            args = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.abspath(__file__)]
            subprocess.Popen([*args, "--camera", str(level.get())])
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


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--camera" in sys.argv:
        camera_window(float(sys.argv[-1]))
    else:
        App().mainloop()
