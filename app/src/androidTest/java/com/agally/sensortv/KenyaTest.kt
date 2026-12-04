package com.agally.sensortv

import android.view.View
import android.view.ViewGroup
import android.widget.Button
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class KenyaTest {
    private fun buttons(v: View): List<Button> = when (v) {
        is Button -> listOf(v)
        is ViewGroup -> (0 until v.childCount).flatMap { buttons(v.getChildAt(it)) }
        else -> emptyList()
    }

    @Test fun kenyaLiveTabOpens() {
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            scenario.onActivity { a -> buttons(a.window.decorView).first { it.text == "Kenya Live" }.performClick() }
            scenario.onActivity { a ->
                val names = buttons(a.window.decorView).map { it.text.toString() }
                assertTrue(names.containsAll(listOf("Citizen TV", "KTN News", "Capital FM")))
            }
        }
    }
}
