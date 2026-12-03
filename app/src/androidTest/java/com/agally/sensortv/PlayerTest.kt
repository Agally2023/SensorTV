package com.agally.sensortv

import android.content.Context
import android.view.View
import android.view.ViewGroup
import android.widget.ListView
import androidx.media3.ui.PlayerView
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/** Plays a test stream served by the build machine (10.0.2.2 from the emulator). */
@RunWith(AndroidJUnit4::class)
class PlayerTest {
    private inline fun <reified T : View> find(root: View): T? {
        val queue = ArrayDeque(listOf(root))
        while (queue.isNotEmpty()) {
            val v = queue.removeFirst()
            if (v is T) return v
            if (v is ViewGroup) for (i in 0 until v.childCount) queue.add(v.getChildAt(i))
        }
        return null
    }

    @Test fun channelPlaysInVisiblePlayer() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        context.getSharedPreferences("MainActivity", Context.MODE_PRIVATE).edit()
            .putString("playlist", "http://10.0.2.2:8000/list.m3u").commit()
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            fun waitFor(what: String, check: (View) -> Boolean) {
                val end = System.currentTimeMillis() + 60_000
                var ok = false
                while (!ok && System.currentTimeMillis() < end) {
                    scenario.onActivity { ok = check(it.window.decorView) }
                    Thread.sleep(500)
                }
                assertTrue(what, ok)
            }
            waitFor("playlist loaded") { (find<ListView>(it)?.count ?: 0) == 1 }
            scenario.onActivity {
                val list = find<ListView>(it.window.decorView)!!
                list.performItemClick(null, 0, 0)
            }
            waitFor("video is playing in a visible player") {
                val view = find<PlayerView>(it)!!
                val player = view.player!!
                view.height > 150 * view.resources.displayMetrics.density &&
                    player.currentPosition > 1000 && player.videoSize.height > 0
            }
        }
    }
}
