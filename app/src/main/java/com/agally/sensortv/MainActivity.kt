package com.agally.sensortv

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.ActivityInfo
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.provider.Settings
import android.text.Editable
import android.text.TextWatcher
import android.content.pm.PackageManager
import android.hardware.usb.UsbManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.wifi.WifiManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowManager
import android.widget.*
import androidx.activity.OnBackPressedCallback
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.core.content.ContextCompat
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.PlayerView
import java.net.URL
import java.util.concurrent.Executors
import kotlin.concurrent.thread

private const val PLAYLIST = "https://iptv-org.github.io/iptv/countries/ke.m3u"
private const val RELEASES = "https://api.github.com/repos/Agally2023/SensorTV/releases"
private val BG = Color.parseColor("#0B1020")
private val CARD = Color.parseColor("#1B2540")
private val ACCENT = Color.parseColor("#4F7CFF")

class MainActivity : ComponentActivity() {
    private var channels = listOf<Channel>()
    private lateinit var tabBar: View
    private val tabButtons = mutableListOf<Button>()
    private var exitFullscreen: (() -> Unit)? = null
    private val back = object : OnBackPressedCallback(false) {
        override fun handleOnBackPressed() { exitFullscreen?.invoke() }
    }
    private val askLocation = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        if (it[Manifest.permission.ACCESS_FINE_LOCATION] == true) show(tab)
        else toast("Precise location is needed to list WiFi networks")
    }
    private lateinit var content: LinearLayout
    private val handler = Handler(Looper.getMainLooper())
    private val analysisThread = Executors.newSingleThreadExecutor()
    private var cameraProvider: ProcessCameraProvider? = null
    private var player: ExoPlayer? = null
    private var tab = 0
    private var screen = 0 // bumps on every tab change so late callbacks are ignored
    @Volatile private var sensitivity = 50

    private val askCamera = registerForActivityResult(ActivityResultContracts.RequestPermission()) {
        if (it) show(2) else toast("Camera permission is needed for this tab")
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        tab = savedInstanceState?.getInt("tab") ?: 0
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; fitsSystemWindows = true; setBackgroundColor(BG)
        }
        val bar = LinearLayout(this)
        listOf("Live TV", "Football", "Camera", "WiFi", "Tuner", "Update", "FIFA+").forEachIndexed { i, title ->
            val b = button(title) { show(i) }
            tabButtons.add(b)
            bar.addView(b, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { setMargins(6, 8, 6, 8) })
        }
        tabBar = HorizontalScrollView(this).apply { addView(bar) }
        content = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(16, 0, 16, 0) }
        root.addView(tabBar)
        root.addView(content, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
        setContentView(root)
        onBackPressedDispatcher.addCallback(this, back)
        if (savedInstanceState == null) autoCheck()
    }

    override fun onStart() { super.onStart(); show(tab) }
    override fun onStop() { release(); super.onStop() }
    override fun onSaveInstanceState(out: Bundle) { out.putInt("tab", tab); super.onSaveInstanceState(out) }
    override fun onDestroy() { analysisThread.shutdown(); super.onDestroy() }

    private fun release() {
        exitFullscreen?.invoke()
        screen++
        handler.removeCallbacksAndMessages(null)
        cameraProvider?.unbindAll()
        player?.release(); player = null
        window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
    }

    private fun show(i: Int) {
        release()
        tab = i
        content.removeAllViews()
        tabButtons.forEachIndexed { n, b -> paint(b, n == i) }
        when (i) { 0 -> liveTv(false); 1 -> liveTv(true); 2 -> camera(); 3 -> wifi(); 4 -> tuner(); 5 -> update(); else -> fifa() }
    }

    private fun text(value: String) = TextView(this).apply { text = value; textSize = 16f; setPadding(32, 16, 32, 16) }
    private fun button(title: String, action: () -> Unit) = Button(this).apply {
        text = title; isAllCaps = false; textSize = 13f; setTextColor(Color.WHITE); stateListAnimator = null
        setPadding(28, 12, 28, 12); minWidth = 0; minimumWidth = 0
        paint(this, false)
        setOnClickListener { action() }
    }
    private fun paint(b: Button, selected: Boolean) {
        b.background = GradientDrawable().apply { cornerRadius = 24f; setColor(if (selected) ACCENT else CARD) }
    }
    private fun row(vararg buttons: Button) = LinearLayout(this).apply {
        buttons.forEach { addView(it, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f).apply { setMargins(4, 4, 4, 4) }) }
    }
    private fun open(intent: Intent) {
        try { startActivity(intent) } catch (e: Exception) { toast("No app can open this") }
    }
    private fun web(url: String) = open(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
    private fun toast(m: String) = Toast.makeText(this, m, Toast.LENGTH_LONG).show()
    private fun add(v: View, weight: Float = 0f) =
        content.addView(v, LinearLayout.LayoutParams(MATCH_PARENT, if (weight > 0) 0 else WRAP_CONTENT, weight))
    private fun keepOn() = window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
    private fun logNote() = if (EventLog.enabled) "Cloud logging on" else "Cloud logging off (no Supabase keys)"

    private fun slider(initial: Int, change: (Int) -> Unit) = SeekBar(this).apply {
        max = 100; progress = initial
        setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(s: SeekBar?, p: Int, user: Boolean) = change(p)
            override fun onStartTrackingTouch(s: SeekBar?) {}
            override fun onStopTrackingTouch(s: SeekBar?) {}
        })
    }

    // ---- Camera motion detection ----
    private fun camera() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            add(text("Camera motion detection needs camera access."))
            add(button("Allow camera") { askCamera.launch(Manifest.permission.CAMERA) })
            return
        }
        keepOn()
        val status = text("Starting camera. ${logNote()}")
        val preview = PreviewView(this)
        add(status); add(text("Sensitivity")); add(slider(sensitivity) { sensitivity = it }); add(preview, 1f)
        val mine = screen
        val future = ProcessCameraProvider.getInstance(this)
        future.addListener({
            if (mine != screen) return@addListener
            try {
                val provider = future.get()
                cameraProvider = provider
                val view = Preview.Builder().build().also { it.setSurfaceProvider(preview.surfaceProvider) }
                val analysis = ImageAnalysis.Builder()
                    .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST).build()
                var previous = IntArray(0)
                analysis.setAnalyzer(analysisThread) { image ->
                    val current = sample(image)
                    image.close()
                    val score = motionScore(previous, current)
                    previous = current
                    // Higher sensitivity means a lower threshold (0.5% to 20.5% of pixels).
                    val threshold = 0.5 + (100 - sensitivity) * 0.2
                    runOnUiThread {
                        if (mine == screen) {
                            val moving = score > threshold
                            status.text = "%s  (%.1f%%). %s".format(if (moving) "MOTION" else "Still", score, logNote())
                            if (moving) EventLog.motion("camera", score)
                        }
                    }
                }
                provider.unbindAll()
                provider.bindToLifecycle(this, CameraSelector.DEFAULT_BACK_CAMERA, view, analysis)
            } catch (e: Exception) {
                status.text = "Camera error: ${e.message}"
            }
        }, ContextCompat.getMainExecutor(this))
    }

    /** Brightness of every 8th pixel, from the Y plane. */
    private fun sample(image: ImageProxy): IntArray {
        val plane = image.planes[0]
        val buffer = plane.buffer
        val w = image.width / 8
        val h = image.height / 8
        return IntArray(w * h) { i ->
            buffer.get((i / w) * 8 * plane.rowStride + (i % w) * 8 * plane.pixelStride).toInt() and 0xFF
        }
    }

    // ---- WiFi networks and signal motion (crude) ----
    @Suppress("DEPRECATION", "MissingPermission")
    private fun networks(wm: WifiManager) {
        val list = ListView(this)
        val note = text("Tap a network to connect in Android settings.")
        add(button("Scan nearby networks") {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
                askLocation.launch(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION))
            } else {
                val mine = screen
                note.text = "Scanning..."
                wm.startScan()
                handler.postDelayed({
                    if (mine == screen) {
                        val found = wm.scanResults.filter { it.SSID.isNotEmpty() }.sortedByDescending { it.level }.distinctBy { it.SSID }
                        list.adapter = ArrayAdapter(this, android.R.layout.simple_list_item_1, found.map { "${it.SSID}   ${it.level} dBm" })
                        note.text = if (found.isEmpty()) "None listed. Turn on WiFi and Location." else "${found.size} networks. Tap one to connect."
                    }
                }, 4000)
            }
        })
        add(note); add(list, 1f)
        list.setOnItemClickListener { _, _, _, _ ->
            open(Intent(if (android.os.Build.VERSION.SDK_INT >= 29) Settings.Panel.ACTION_WIFI else Settings.ACTION_WIFI_SETTINGS))
        }
        add(button("Bluetooth settings") { open(Intent(Settings.ACTION_BLUETOOTH_SETTINGS)) })
    }

    @Suppress("DEPRECATION")
    private fun wifi() {
        keepOn()
        val status = text("Collecting signal readings...")
        var level = 50
        add(text("Estimates movement from WiFi signal changes. This is rough: keep the phone still, and expect false alarms."))
        add(text("Sensitivity")); add(slider(level) { level = it }); add(status); add(text(logNote()))
        val wm = applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
        val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        networks(wm)
        val readings = ArrayDeque<Int>()
        handler.post(object : Runnable {
            override fun run() {
                val onWifi = cm.getNetworkCapabilities(cm.activeNetwork)
                    ?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true
                if (!onWifi) {
                    readings.clear(); status.text = "Connect to a WiFi network."
                } else {
                    val rssi = wm.connectionInfo.rssi
                    readings.addLast(rssi)
                    if (readings.size > 20) readings.removeFirst()
                    val s = spread(readings)
                    val moving = readings.size >= 10 && s > 0.5 + (100 - level) * 0.05
                    status.text = "%d dBm, variation %.1f: %s".format(rssi, s,
                        if (readings.size < 10) "warming up" else if (moving) "MOTION" else "still")
                    if (moving) EventLog.motion("wifi", s)
                }
                handler.postDelayed(this, 500)
            }
        })
    }

    // ---- Live TV and football ----
    private fun favorites(): List<Channel> = runCatching {
        val a = JSONArray(getPreferences(Context.MODE_PRIVATE).getString("favorites", "[]"))
        List(a.length()) { a.getJSONObject(it) }.map { o ->
            val h = o.optJSONObject("headers") ?: JSONObject()
            Channel(o.getString("name"), o.getString("url"), o.optString("group"),
                h.keys().asSequence().associateWith { h.getString(it) })
        }
    }.getOrDefault(emptyList())

    private fun saveFavorites(list: List<Channel>) {
        val a = JSONArray()
        list.forEach {
            a.put(JSONObject().put("name", it.name).put("url", it.url).put("group", it.group)
                .put("headers", JSONObject(it.headers)))
        }
        getPreferences(Context.MODE_PRIVATE).edit().putString("favorites", a.toString()).apply()
    }

    private fun reachable(c: Channel): Boolean {
        if (!c.url.startsWith("http", ignoreCase = true)) return true
        return runCatching {
            val h = URL(c.url).openConnection() as HttpURLConnection
            h.connectTimeout = 8_000; h.readTimeout = 8_000
            c.headers.forEach { (k, v) -> h.setRequestProperty(k, v) }
            try {
                h.responseCode in 200..299 && h.contentType?.startsWith("text/html") != true
            } finally { h.disconnect() }
        }.getOrDefault(false)
    }

    private fun liveTv(football: Boolean) {
        keepOn()
        val mine = screen
        val prefs = getPreferences(Context.MODE_PRIVATE)
        val status = text(if (channels.isEmpty()) "Load a playlist in Live TV." else "Tap a channel. Hold to add or remove a favorite.")
        val video = PlayerView(this)
        val list = ListView(this)
        val search = EditText(this).apply { hint = "Search"; setSingleLine() }
        val groups = Spinner(this)
        val http = DefaultHttpDataSource.Factory().setAllowCrossProtocolRedirects(true)
        val exo = ExoPlayer.Builder(this)
            .setMediaSourceFactory(DefaultMediaSourceFactory(DefaultDataSource.Factory(this, http))).build()
        player = exo
        video.player = exo
        var shown = listOf<Channel>()
        var current: Channel? = null
        var retries = 0
        var triedHls = false

        fun play(c: Channel) {
            handler.removeCallbacksAndMessages(null)
            current = c; retries = 0; triedHls = false; status.text = c.name
            http.setUserAgent(c.headers["User-Agent"])
            http.setDefaultRequestProperties(c.headers.filterKeys { it != "User-Agent" })
            exo.setMediaItem(MediaItem.fromUri(c.url)); exo.prepare(); exo.play()
        }
        exo.addListener(object : Player.Listener {
            override fun onPlayerError(error: PlaybackException) {
                val c = current
                if (c != null && !triedHls && error.errorCode == PlaybackException.ERROR_CODE_PARSING_CONTAINER_UNSUPPORTED) {
                    // Some HLS addresses do not end in .m3u8, so name the format explicitly.
                    triedHls = true
                    exo.setMediaItem(MediaItem.Builder().setUri(c.url).setMimeType(MimeTypes.APPLICATION_M3U8).build())
                    exo.prepare()
                } else if (retries < 2) {
                    retries++
                    status.text = "${current?.name}: reconnecting ($retries of 2)"
                    handler.postDelayed({ exo.seekToDefaultPosition(); exo.prepare() }, 3000)
                } else status.text = "${current?.name}: did not play (${error.errorCodeName}). Try Open in VLC."
            }
        })

        fun refresh() {
            val selected = groups.selectedItem as? String ?: "All groups"
            val pool = if (selected == "Favorites") favorites() else channels
            shown = pool.filter {
                (!football || isFootball(it)) && it.name.contains(search.text, ignoreCase = true) &&
                    (selected == "All groups" || selected == "Favorites" || it.group == selected)
            }
            list.adapter = ArrayAdapter(this, android.R.layout.simple_list_item_1, shown.map { it.name })
        }
        fun fillGroups() {
            val names = listOf("All groups", "Favorites") + channels.map { it.group }.filter { it.isNotEmpty() }.distinct().sorted()
            groups.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item, names)
            refresh()
        }
        fun step(delta: Int) {
            if (shown.isEmpty()) return
            val i = shown.indexOf(current)
            play(shown[if (i < 0) 0 else (i + delta + shown.size) % shown.size])
        }
        list.setOnItemClickListener { _, _, i, _ -> play(shown[i]) }
        list.setOnItemLongClickListener { _, _, i, _ ->
            val c = shown[i]
            val saved = favorites()
            val had = saved.any { it.url == c.url }
            saveFavorites(if (had) saved.filter { it.url != c.url } else saved + c)
            toast(if (had) "Removed from favorites" else "Added to favorites")
            refresh(); true
        }
        search.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
            override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) = refresh()
            override fun afterTextChanged(s: Editable?) {}
        })
        groups.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(p: AdapterView<*>?, v: View?, i: Int, id: Long) = refresh()
            override fun onNothingSelected(p: AdapterView<*>?) {}
        }

        val videoHeight = minOf(resources.displayMetrics.widthPixels * 9 / 16, resources.displayMetrics.heightPixels * 2 / 5)
        fun sizeVideo(full: Boolean) {
            video.layoutParams = LinearLayout.LayoutParams(MATCH_PARENT, if (full) 0 else videoHeight, if (full) 1f else 0f)
        }
        val hidden = mutableListOf<View>()
        fun fullscreen() {
            hidden.addAll((0 until content.childCount).map { content.getChildAt(it) }
                .filter { it !== video && it.visibility == View.VISIBLE })
            hidden.add(tabBar)
            hidden.forEach { it.visibility = View.GONE }
            requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
            window.addFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN)
            back.isEnabled = true
            sizeVideo(true)
            exitFullscreen = {
                sizeVideo(false)
                hidden.forEach { it.visibility = View.VISIBLE }; hidden.clear()
                requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
                window.clearFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN)
                back.isEnabled = false; exitFullscreen = null
            }
        }

        content.addView(video)
        sizeVideo(false)
        add(row(button("Previous") { step(-1) }, button("Next") { step(1) }, button("Full screen") { fullscreen() }))
        val options = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        fun option(v: View) = options.addView(v, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        val openVlc = button("Open in VLC") {
            val c = current
            if (c == null) toast("Choose a channel first") else {
                exo.pause()
                open(Intent(Intent.ACTION_VIEW).setDataAndType(Uri.parse(c.url), "video/*").setPackage("org.videolan.vlc"))
            }
        }
        add(row(openVlc, button("Playlist and search") {
            options.visibility = if (options.visibility == View.VISIBLE) View.GONE else View.VISIBLE
        }))
        add(status)
        if (football) {
            add(row(button("FIFA+ on DAZN") { web("https://www.dazn.com") },
                button("SuperSport") { web("https://supersport.com") }, button("DStv") { web("https://www.dstv.com") }))
        } else {
            val url = EditText(this).apply { setSingleLine(); setText(prefs.getString("playlist", PLAYLIST)) }
            val load = button("Load channels") {
                val address = url.text.toString().trim()
                status.text = "Loading..."
                thread {
                    val result = runCatching {
                        val c = URL(address).openConnection()
                        c.connectTimeout = 15_000; c.readTimeout = 15_000
                        parseM3u(c.getInputStream().bufferedReader().use { it.readText() }).filter { isStream(it.url) }
                    }
                    runOnUiThread {
                        if (mine != screen) return@runOnUiThread
                        result.onSuccess {
                            channels = it
                            prefs.edit().putString("playlist", address).apply()
                            status.text = "${it.size} channels. Hold one to add a favorite."
                            fillGroups()
                        }.onFailure { status.text = "Could not load the playlist. Check your connection and the address." }
                    }
                }
            }
            val working = button("Show working only") {}
            working.setOnClickListener {
                val pool = channels
                if (pool.isEmpty()) return@setOnClickListener
                working.isEnabled = false; status.text = "Checking ${pool.size} channels..."
                thread {
                    val workers = Executors.newFixedThreadPool(16)
                    val good = pool.map { c -> c to workers.submit<Boolean> { reachable(c) } }
                        .filter { it.second.get() }.map { it.first }
                    workers.shutdown()
                    runOnUiThread {
                        if (mine != screen || pool !== channels) return@runOnUiThread
                        channels = good; working.isEnabled = true
                        status.text = "${good.size} of ${pool.size} answered. Load channels restores all."
                        fillGroups()
                    }
                }
            }
            option(url); option(row(load, working))
            if (channels.isEmpty()) load.post { load.performClick() }
        }
        option(search); option(groups)
        options.visibility = if (channels.isEmpty() && !football) View.VISIBLE else View.GONE
        add(options); add(list, 1f)
        fillGroups()
    }

    // ---- FIFA+ on DAZN ----
    private fun fifa() {
        add(text("FIFA+ content is on DAZN. Sign in with your DAZN account. It plays in the DAZN app or website, " +
            "and what is free or available depends on DAZN and your country."))
        add(button("Open FIFA+ on DAZN") {
            val app = packageManager.getLaunchIntentForPackage("com.dazn")
            if (app != null) open(app) else web("https://www.dazn.com")
        })
        add(button("Get the DAZN app") { web("https://play.google.com/store/apps/details?id=com.dazn") })
    }

    // ---- Updates from GitHub releases ----
    private fun newestRelease(): Pair<Int, JSONObject>? {
        val c = URL("$RELEASES?per_page=100").openConnection()
        c.connectTimeout = 15_000; c.readTimeout = 15_000
        val a = JSONArray(c.getInputStream().bufferedReader().use { it.readText() })
        return List(a.length()) { a.getJSONObject(it) }
            .mapNotNull { r -> androidBuild(r.getString("tag_name"))?.let { it to r } }
            .maxByOrNull { it.first }
    }

    private fun zipLink(release: JSONObject): String? {
        val assets = release.getJSONArray("assets")
        return List(assets.length()) { assets.getJSONObject(it) }
            .firstOrNull { it.getString("name") == "SensorTV-android.zip" }
            ?.getString("browser_download_url")
    }

    /** Checks at launch and offers a newer build without visiting the Update tab. */
    private fun autoCheck() {
        thread {
            val newest = runCatching { newestRelease() }.getOrNull() ?: return@thread
            runOnUiThread {
                val link = zipLink(newest.second)
                if (newest.first > BuildConfig.VERSION_CODE && link != null && !isFinishing && !isDestroyed) {
                    android.app.AlertDialog.Builder(this)
                        .setTitle("Update available")
                        .setMessage("SensorTV build ${newest.first} is ready.")
                        .setPositiveButton("Get update") { _, _ -> web(link) }
                        .setNegativeButton("Later", null)
                        .show()
                }
            }
        }
    }

    private fun update() {
        val mine = screen
        val status = text("Updates come from github.com/Agally2023/SensorTV.")
        var link: String? = null
        add(text("Installed build: ${BuildConfig.VERSION_CODE}"))
        add(status)
        add(button("Check for updates") {
            status.text = "Checking GitHub..."
            thread {
                val result = runCatching { newestRelease() }
                runOnUiThread {
                    if (mine != screen) return@runOnUiThread
                    result.onSuccess { newest ->
                        link = null
                        if (newest == null || newest.first <= BuildConfig.VERSION_CODE) status.text = "You have the latest build."
                        else {
                            link = zipLink(newest.second)
                            status.text = "Build ${newest.first} is available."
                        }
                    }.onFailure { status.text = "Could not check. Try again later." }
                }
            }
        })
        add(button("Download update (zip)") { link?.let { web(it) } ?: toast("Check for updates first") })
        add(text("Unzip it in My Files. Uninstall the old SensorTV before installing the new APK (this clears favorites)."))
    }

    // ---- USB tuner ----
    private fun tuner() {
        val status = text("")
        fun scan() {
            val devices = (getSystemService(Context.USB_SERVICE) as UsbManager).deviceList.values
            status.text = if (devices.isEmpty()) "No USB device found."
            else devices.joinToString("\n") { "%s (vendor %04x, product %04x)".format(it.productName ?: "USB device", it.vendorId, it.productId) }
        }
        add(text("Kenya broadcasts DVB-T2. Plug a USB DVB-T2 tuner in through an OTG adapter, then scan. This screen only identifies the device; video playback needs a driver for your exact model."))
        add(button("Scan USB") { scan() }); add(status); scan()
        add(text("Your phone's mobile, WiFi, Bluetooth and FM radios cannot receive broadcast TV."))
        add(button("Find tuner apps in Play Store") { web("https://play.google.com/store/search?q=DVB-T2%20USB%20tuner&c=apps") })
    }
}
