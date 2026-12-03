"""SensorTV for Windows."""
import os, re, subprocess, sys, threading, urllib.request
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

PLAYLIST = "https://iptv-org.github.io/iptv/countries/ke.m3u"


def parse_m3u(text):
    channels, name = [], None
    for line in text.lstrip("\ufeff").splitlines():
        line = line.strip()
        if line.startswith("#EXTINF"):
            m = re.match(r'(?:[^,"]|"[^"]*")*,(.*)', line)
            name = m.group(1).strip() if m else ""
        elif line and not line.startswith("#"):
            if name is not None:
                channels.append((name or line, line))
            name = None
    return channels


def is_stream(url):
    # Only network streams from a playlist reach VLC, never options or local paths.
    return url.lower().startswith(("http://", "https://", "rtsp://", "rtmp://", "udp://", "rtp://"))


def run(args):
    p = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return (p.stdout + p.stderr).strip() or "No results."


def powershell(command):
    return run(["powershell", "-NoProfile", "-Command", command])


def find_vlc():
    for var in ("ProgramFiles", "ProgramFiles(x86)"):
        path = os.path.join(os.environ.get(var, ""), "VideoLAN", "VLC", "vlc.exe")
        if os.path.isfile(path):
            return path


def vlc(*args):
    path = find_vlc()
    if not path:
        messagebox.showerror("SensorTV", "Install VLC from videolan.org first.")
        return
    subprocess.Popen([path, *args])


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("SensorTV")
        self.geometry("800x560")
        tabs = ttk.Notebook(self)
        tabs.pack(fill="both", expand=True)
        for title, build in (("Internet TV", self.internet_tv), ("Broadcast TV", self.broadcast),
                             ("Radio", self.radio), ("WiFi", self.wifi),
                             ("Bluetooth and USB", self.devices), ("Camera", self.camera)):
            frame = ttk.Frame(tabs, padding=10)
            tabs.add(frame, text=title)
            build(frame)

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
        box = tk.Text(frame, wrap="none")
        def show(value):
            box.delete("1.0", "end")
            box.insert("end", value)
        return box, show

    def internet_tv(self, f):
        source = tk.StringVar(value=PLAYLIST)
        ttk.Label(f, text="Playlist address or file (M3U / M3U8)").pack(anchor="w")
        ttk.Entry(f, textvariable=source).pack(fill="x")
        row = ttk.Frame(f)
        row.pack(fill="x", pady=5)
        listing = tk.Listbox(f)
        channels = []
        def load():
            where = source.get().strip()
            def read():
                if where.lower().startswith(("http://", "https://")):
                    with urllib.request.urlopen(where, timeout=20) as r:
                        return parse_m3u(r.read().decode("utf-8", "replace"))
                with open(where, encoding="utf-8", errors="replace") as fh:
                    return parse_m3u(fh.read())
            def done(found):
                channels[:] = [c for c in found if is_stream(c[1])]
                listing.delete(0, "end")
                for name, _ in channels:
                    listing.insert("end", name)
                if not channels:
                    messagebox.showinfo("SensorTV", "No channels found.")
            self.background(read, done)
        def browse():
            path = filedialog.askopenfilename(filetypes=[("Playlists", "*.m3u *.m3u8"), ("All", "*.*")])
            if path:
                source.set(path)
                load()
        def play(_=None):
            if listing.curselection():
                vlc(channels[listing.curselection()[0]][1])
        for text, action in (("Load", load), ("Open file", browse), ("Play in VLC", play)):
            ttk.Button(row, text=text, command=action).pack(side="left", padx=(0, 5))
        listing.bind("<Double-Button-1>", play)
        listing.pack(fill="both", expand=True)

    def broadcast(self, f):
        ttk.Label(f, text="Needs a USB DVB-T2 tuner with Windows (BDA) drivers, an antenna and VLC.\n"
                  "Enter the frequency of a multiplex in your area.").pack(anchor="w")
        mhz = tk.StringVar()
        ttk.Label(f, text="Frequency (MHz)").pack(anchor="w", pady=(10, 0))
        ttk.Entry(f, textvariable=mhz).pack(anchor="w")
        def tune():
            try:
                hz = int(float(mhz.get()) * 1_000_000)
            except (ValueError, OverflowError):
                messagebox.showerror("SensorTV", "Enter a number, in MHz.")
                return
            vlc(f"dvb-t2://frequency={hz}", "--dvb-bandwidth=8")
        ttk.Button(f, text="Tune in VLC", command=tune).pack(anchor="w", pady=5)

    def radio(self, f):
        ttk.Label(f, text="FM and other radio need an RTL-SDR dongle and SDR software such as SDR++.\n"
                  "Internet radio playlists work in the Internet TV tab.").pack(anchor="w")
        def launch():
            path = filedialog.askopenfilename(title="Select your SDR program", filetypes=[("Programs", "*.exe")])
            if path:
                subprocess.Popen([path], cwd=os.path.dirname(path))
        ttk.Button(f, text="Open SDR program", command=launch).pack(anchor="w", pady=10)

    def wifi(self, f):
        box, show = self.output(f)
        row = ttk.Frame(f)
        row.pack(fill="x")
        name = tk.StringVar()
        def command(*args):
            self.background(lambda: run(["netsh", "wlan", *args]), show)
        ttk.Button(row, text="Nearby networks", command=lambda: command("show", "networks", "mode=bssid")).pack(side="left")
        ttk.Button(row, text="Saved networks", command=lambda: command("show", "profiles")).pack(side="left", padx=5)
        ttk.Entry(row, textvariable=name).pack(side="left")
        ttk.Button(row, text="Connect to saved", command=lambda: name.get() and command("connect", f"name={name.get()}")).pack(side="left", padx=5)
        ttk.Button(row, text="Add new", command=lambda: os.startfile("ms-settings:network-wifi")).pack(side="left")
        box.pack(fill="both", expand=True, pady=5)

    def devices(self, f):
        box, show = self.output(f)
        row = ttk.Frame(f)
        row.pack(fill="x")
        def listing(kind):
            self.background(lambda: powershell(
                f"Get-PnpDevice -PresentOnly -Class {kind} | Format-Table Status,FriendlyName -AutoSize | Out-String -Width 200"), show)
        ttk.Button(row, text="Bluetooth devices", command=lambda: listing("Bluetooth")).pack(side="left")
        ttk.Button(row, text="USB and tuners", command=lambda: listing("USB,Media")).pack(side="left", padx=5)
        ttk.Button(row, text="Pair or connect", command=lambda: os.startfile("ms-settings:bluetooth")).pack(side="left")
        box.pack(fill="both", expand=True, pady=5)

    def camera(self, f):
        ttk.Label(f, text="Webcam motion detection. Press Q in the video window to stop.").pack(anchor="w")
        level = tk.IntVar(value=50)
        ttk.Label(f, text="Sensitivity (set before starting)").pack(anchor="w", pady=(10, 0))
        ttk.Scale(f, from_=0, to=100, variable=level).pack(fill="x")
        def start():
            args = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.abspath(__file__)]
            subprocess.Popen([*args, "--camera", str(level.get())])
        ttk.Button(f, text="Start camera", command=start).pack(anchor="w", pady=10)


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
    assert parse_m3u(sample) == [("One", "http://x/1"), ("Two", "http://x/2")]
    assert is_stream("HTTPS://x") and not is_stream("--intf=dummy") and not is_stream("C:\\a.exe")
    import cv2  # confirms the camera library is bundled
    app = App(); app.update(); app.destroy()


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--camera" in sys.argv:
        camera_window(float(sys.argv[-1]))
    else:
        App().mainloop()
