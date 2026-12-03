package com.agally.sensortv

import kotlin.math.abs
import kotlin.math.sqrt

data class Channel(
    val name: String,
    val url: String,
    val group: String = "",
    val headers: Map<String, String> = emptyMap(),
)

fun isStream(url: String) = listOf("http://", "https://", "rtsp://", "rtmp://", "udp://", "rtp://")
    .any { url.startsWith(it, ignoreCase = true) }

fun isFootball(c: Channel) =
    Regex("sport|football|soccer|futbol|fifa", RegexOption.IGNORE_CASE).containsMatchIn(c.name + " " + c.group)

/** Build number from a release tag such as "android-12", or null. */
fun androidBuild(tag: String): Int? = Regex("android-(\\d+)").matchEntire(tag)?.groupValues?.get(1)?.toIntOrNull()

fun parseM3u(text: String): List<Channel> {
    val out = mutableListOf<Channel>()
    var name: String? = null
    var group = ""
    val headers = mutableMapOf<String, String>()
    for (raw in text.lineSequence()) {
        val line = raw.trim().removePrefix("﻿")
        if (line.startsWith("#EXTINF")) {
            // The title follows the first comma that is outside quoted attributes.
            var quoted = false
            var comma = -1
            for (i in line.indices) {
                if (line[i] == '"') quoted = !quoted
                else if (line[i] == ',' && !quoted) { comma = i; break }
            }
            name = if (comma >= 0) line.substring(comma + 1).trim() else ""
            group = Regex("group-title=\"([^\"]*)\"").find(line)?.groupValues?.get(1) ?: ""
            headers.clear()
        } else if (line.startsWith("#EXTVLCOPT:http-user-agent=")) {
            headers["User-Agent"] = line.substringAfter('=')
        } else if (line.startsWith("#EXTVLCOPT:http-referrer=")) {
            headers["Referer"] = line.substringAfter('=')
        } else if (line.isNotEmpty() && !line.startsWith("#")) {
            val n = name
            if (n != null) out.add(Channel(n.ifEmpty { line }, line, group, headers.toMap()))
            name = null
        }
    }
    return out
}

/** Percentage of sampled pixels whose brightness changed noticeably. */
fun motionScore(previous: IntArray, current: IntArray): Double {
    if (previous.size != current.size || current.isEmpty()) return 0.0
    var changed = 0
    for (i in current.indices) if (abs(current[i] - previous[i]) > 25) changed++
    return changed * 100.0 / current.size
}

/** Standard deviation of recent signal-strength readings, in dB. */
fun spread(values: Collection<Int>): Double {
    if (values.size < 2) return 0.0
    val mean = values.average()
    return sqrt(values.sumOf { (it - mean) * (it - mean) } / values.size)
}
