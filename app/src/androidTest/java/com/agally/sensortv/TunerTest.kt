package com.agally.sensortv

import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.PlayerView
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.io.DataInputStream
import java.io.DataOutputStream
import java.net.InetAddress
import java.net.ServerSocket
import kotlin.concurrent.thread

/** A stand-in for the driver app: same TCP protocol, streaming a generated two-channel multiplex. */
@RunWith(AndroidJUnit4::class)
class TunerTest {
    @Test fun scansAndPlaysSecondChannel() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val mux = instrumentation.context.assets.open("mux.ts").readBytes()
        val loopback = InetAddress.getByName(null)
        val control = ServerSocket(0, 1, loopback)
        val transfer = ServerSocket(0, 1, loopback)
        val tuned = java.util.concurrent.atomic.AtomicLong()
        thread(isDaemon = true) {
            runCatching {
                val s = control.accept()
                val input = DataInputStream(s.getInputStream())
                val output = DataOutputStream(s.getOutputStream())
                while (true) {
                    val command = input.readUnsignedByte()
                    val values = LongArray(input.readUnsignedByte()) { input.readLong() }
                    if (command == 2) tuned.set(values[0])
                    val reply = if (command == 3) longArrayOf(1, 0, 0, 0, 0, 0, 0, 0, if (tuned.get() == 474_000_000L) 1 else 0)
                        else longArrayOf(1)
                    output.writeByte(command); output.writeByte(reply.size)
                    reply.forEach { output.writeLong(it) }
                    output.flush()
                }
            }
        }
        thread(isDaemon = true) {
            runCatching {
                val out = transfer.accept().getOutputStream()
                var at = 0
                while (true) {
                    val n = minOf(188 * 100, mux.size - at)
                    out.write(mux, at, n)
                    at = (at + n) % mux.size
                    Thread.sleep(n * 1000L / 187_500) // 1.5 Mbit/s, as broadcast
                }
            }
        }
        val client = DvbClient(control.localPort, transfer.localPort)
        assertTrue(client.scan(482_000_000, 1, 300).isEmpty())
        val found = client.scan(474_000_000, 1)
        assertEquals(listOf("First", "Second"), found.map { it.name })
        client.select(found[1])
        lateinit var player: ExoPlayer
        val scenario = ActivityScenario.launch(MainActivity::class.java)
        scenario.onActivity { activity ->
            // Video is only decoded when there is a real view to draw it.
            val view = PlayerView(activity)
            activity.setContentView(view)
            player = ExoPlayer.Builder(instrumentation.targetContext).build()
            view.player = player
            player.setMediaSource(dvbSource(client, found[1])); player.prepare(); player.play()
        }
        var state = ""
        var playing = false
        val end = System.currentTimeMillis() + 30_000
        while (!playing && System.currentTimeMillis() < end) {
            instrumentation.runOnMainSync {
                playing = player.videoSize.width == 640 && player.currentPosition > 1000
                state = "state=${player.playbackState} size=${player.videoSize.width} at=${player.currentPosition} ${player.playerError}"
            }
            Thread.sleep(300)
        }
        instrumentation.runOnMainSync { player.release() }
        client.close()
        scenario.close()
        assertTrue(state, playing)
    }
}
