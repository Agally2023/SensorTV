package com.agally.sensortv

import android.Manifest
import android.content.Context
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
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.PlayerView
import java.net.URL
import java.util.concurrent.Executors
import kotlin.concurrent.thread

class MainActivity : ComponentActivity() {
    private lateinit var content: LinearLayout
    private val handler = Handler(Looper.getMainLooper())
    private val analysisThread = Executors.newSingleThreadExecutor()
    private var cameraProvider: ProcessCameraProvider? = null
    private var player: ExoPlayer? = null
    private var tab = 0
    private var screen = 0 // bumps on every tab change so late callbacks are ignored
    @Volatile private var sensitivity = 50

    private val askCamera = registerForActivityResult(ActivityResultContracts.RequestPermission()) {
        if (it) show(0) else toast("Camera permission is needed for this tab")
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        tab = savedInstanceState?.getInt("tab") ?: 0
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; fitsSystemWindows = true }
        val bar = LinearLayout(this)
        listOf("Camera", "WiFi", "Internet TV", "Tuner").forEachIndexed { i, title ->
            bar.addView(button(title) { show(i) }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        }
        content = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        root.addView(bar)
        root.addView(content, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
        setContentView(root)
    }

    override fun onStart() { super.onStart(); show(tab) }
    override fun onStop() { release(); super.onStop() }
    override fun onSaveInstanceState(out: Bundle) { out.putInt("tab", tab); super.onSaveInstanceState(out) }
    override fun onDestroy() { analysisThread.shutdown(); super.onDestroy() }

    private fun release() {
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
        when (i) { 0 -> camera(); 1 -> wifi(); 2 -> internetTv(); else -> tuner() }
    }

    private fun text(value: String) = TextView(this).apply { text = value; textSize = 16f; setPadding(32, 16, 32, 16) }
    private fun button(title: String, action: () -> Unit) = Button(this).apply {
        text = title; isAllCaps = false; textSize = 12f; setOnClickListener { action() }
    }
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

    // ---- WiFi signal motion (crude) ----
    @Suppress("DEPRECATION")
    private fun wifi() {
        keepOn()
        val status = text("Collecting signal readings...")
        var level = 50
        add(text("Estimates movement from WiFi signal changes. This is rough: keep the phone still, and expect false alarms."))
        add(text("Sensitivity")); add(slider(level) { level = it }); add(status); add(text(logNote()))
        val wm = applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
        val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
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

    // ---- Internet TV ----
    private fun internetTv() {
        keepOn()
        val prefs = getPreferences(Context.MODE_PRIVATE)
        val url = EditText(this).apply {
            setSingleLine()
            setText(prefs.getString("playlist", "https://iptv-org.github.io/iptv/countries/ke.m3u"))
        }
        val status = text("Press Load channels.")
        val video = PlayerView(this)
        val list = ListView(this)
        val exo = ExoPlayer.Builder(this).build()
        player = exo
        video.player = exo
        exo.addListener(object : Player.Listener {
            override fun onPlayerError(error: PlaybackException) {
                status.text = "This stream did not play (${error.errorCodeName}). Try another."
            }
        })
        fun play(c: Channel) {
            status.text = c.name
            exo.setMediaItem(MediaItem.fromUri(c.url)); exo.prepare(); exo.play()
            prefs.edit().putString("lastName", c.name).putString("lastUrl", c.url).apply()
        }
        add(url)
        add(button("Load channels") {
            val address = url.text.toString().trim()
            status.text = "Loading..."
            val mine = screen
            thread {
                val result = runCatching {
                    val c = URL(address).openConnection()
                    c.connectTimeout = 15_000; c.readTimeout = 15_000
                    parseM3u(c.getInputStream().bufferedReader().use { it.readText() })
                }
                runOnUiThread {
                    if (mine != screen) return@runOnUiThread
                    result.onSuccess { channels ->
                        prefs.edit().putString("playlist", address).apply()
                        status.text = "${channels.size} channels"
                        list.adapter = ArrayAdapter(this, android.R.layout.simple_list_item_1, channels.map { it.name })
                        list.setOnItemClickListener { _, _, i, _ -> play(channels[i]) }
                    }.onFailure { status.text = "Could not load the playlist. Check your connection and the address." }
                }
            }
        })
        val lastUrl = prefs.getString("lastUrl", null)
        if (lastUrl != null) {
            val lastName = prefs.getString("lastName", "last channel") ?: "last channel"
            add(button("Resume $lastName") { play(Channel(lastName, lastUrl)) })
        }
        add(status); add(video, 1f); add(list, 1f)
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
    }
}
