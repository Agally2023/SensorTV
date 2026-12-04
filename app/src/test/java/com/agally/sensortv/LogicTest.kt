package com.agally.sensortv

import org.junit.Assert.*
import org.junit.Test

class LogicTest {
    @Test fun playlist() {
        val c = parseM3u("#EXTM3U\n#EXTINF:-1 group-title=\"Sports\",One\n#EXTVLCOPT:http-referrer=r\nhttp://a\n#EXTINF:-1,Two\nhttp://b")
        assertEquals(Channel("One", "http://a", "Sports", mapOf("Referer" to "r")), c[0])
        assertEquals(Channel("Two", "http://b"), c[1])
        assertTrue(isFootball(c[0]))
        assertFalse(isStream("file:///x"))
        assertEquals(12, androidBuild("android-12"))
        assertNull(androidBuild("build-7"))
    }

    @Test fun patRoundTrip() {
        val sections = Sections().feed(patPacket(7, 0x123, 0))
        assertEquals(mapOf(7 to 0x123), parsePat(sections.single()))
        assertEquals(474_000_000L, uhfFrequencies().first())
        assertEquals(690_000_000L, uhfFrequencies().last())
    }
}
