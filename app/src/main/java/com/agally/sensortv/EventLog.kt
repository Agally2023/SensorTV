package com.agally.sensortv

import android.util.Log
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

/** Inserts motion events into Supabase. Does nothing until keys are configured. */
object EventLog {
    private val io = Executors.newSingleThreadExecutor()
    private val last = HashMap<String, Long>()
    val enabled get() = BuildConfig.SUPABASE_URL.isNotEmpty() && BuildConfig.SUPABASE_KEY.isNotEmpty()

    @Synchronized
    fun motion(source: String, score: Double) {
        val now = System.currentTimeMillis()
        if (!enabled || now - (last[source] ?: 0L) < 10_000) return
        last[source] = now
        io.execute {
            try {
                val c = URL(BuildConfig.SUPABASE_URL.trimEnd('/') + "/rest/v1/motion_events")
                    .openConnection() as HttpURLConnection
                c.requestMethod = "POST"
                c.connectTimeout = 10_000
                c.readTimeout = 10_000
                c.doOutput = true
                c.setRequestProperty("apikey", BuildConfig.SUPABASE_KEY)
                // Legacy anon keys are JWTs and also go in Authorization.
                if (BuildConfig.SUPABASE_KEY.startsWith("eyJ"))
                    c.setRequestProperty("Authorization", "Bearer " + BuildConfig.SUPABASE_KEY)
                c.setRequestProperty("Content-Type", "application/json")
                c.setRequestProperty("Prefer", "return=minimal")
                c.outputStream.use { it.write("""{"source":"$source","score":$score}""".toByteArray()) }
                if (c.responseCode >= 300) Log.w("SensorTV", "Log failed: ${c.responseCode}")
                c.disconnect()
            } catch (e: Exception) {
                Log.w("SensorTV", "Log failed", e)
            }
        }
    }
}
