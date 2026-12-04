package com.agally.sensortv

import java.io.ByteArrayOutputStream
import java.io.Closeable
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.IOException
import java.net.InetAddress
import java.net.Socket
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

const val TS = 188

data class Service(
    val frequency: Long, val system: Int, val id: Int, val name: String,
    val pmtPid: Int, val pids: List<Int>, val encrypted: Boolean,
)

fun uhfFrequencies() = (21..48).map { (474L + 8 * (it - 21)) * 1_000_000 }

private fun u8(b: ByteArray, i: Int) = b[i].toInt() and 0xFF
private fun u12(b: ByteArray, i: Int) = ((u8(b, i) and 0x0F) shl 8) or u8(b, i + 1)
private fun u13(b: ByteArray, i: Int) = ((u8(b, i) and 0x1F) shl 8) or u8(b, i + 1)
private fun u16(b: ByteArray, i: Int) = (u8(b, i) shl 8) or u8(b, i + 1)
fun pidOf(p: ByteArray) = u13(p, 1)

fun crc32Mpeg(data: ByteArray, length: Int): Int {
    var crc = -1
    for (i in 0 until length) {
        crc = crc xor (u8(data, i) shl 24)
        repeat(8) { crc = if (crc < 0) (crc shl 1) xor 0x04C11DB7 else crc shl 1 }
    }
    return crc
}

/** Rebuilds table sections from the packets of one PID. Returns each complete, CRC-checked section. */
class Sections {
    private var buffer = ByteArrayOutputStream()
    private var started = false

    fun feed(p: ByteArray): List<ByteArray> {
        val out = mutableListOf<ByteArray>()
        var at = 4
        if (u8(p, 3) and 0x20 != 0) at += 1 + u8(p, 4)
        if (u8(p, 3) and 0x10 == 0 || at >= TS) return out
        if (u8(p, 1) and 0x40 != 0) {
            val pointer = u8(p, at)
            at++
            if (at + pointer > TS) return out
            if (started) { buffer.write(p, at, pointer); drain(out) }
            at += pointer
            buffer = ByteArrayOutputStream()
            started = true
        }
        if (started) { buffer.write(p, at, TS - at); drain(out) }
        return out
    }

    private fun drain(out: MutableList<ByteArray>) {
        while (true) {
            val b = buffer.toByteArray()
            if (b.size < 3 || u8(b, 0) == 0xFF) return
            val length = 3 + u12(b, 1)
            if (b.size < length) return
            if (length >= 12 && crc32Mpeg(b, length) == 0) out.add(b.copyOf(length))
            buffer = ByteArrayOutputStream()
            buffer.write(b, length, b.size - length)
        }
    }
}

/** Program number to PMT PID. */
fun parsePat(s: ByteArray): Map<Int, Int> =
    if (u8(s, 0) != 0) emptyMap()
    else (8 until s.size - 4 step 4).filter { u16(s, it) != 0 }.associate { u16(s, it) to u13(s, it + 2) }

/** Program number and the PIDs it needs (clock and elementary streams). */
fun parsePmt(s: ByteArray): Pair<Int, List<Int>>? {
    if (u8(s, 0) != 2) return null
    val pids = linkedSetOf(u13(s, 8))
    var i = 12 + u12(s, 10)
    while (i + 5 <= s.size - 4) {
        pids.add(u13(s, i + 1))
        i += 5 + u12(s, i + 3)
    }
    return u16(s, 3) to pids.filter { it != 0x1FFF }
}

private fun dvbText(b: ByteArray, from: Int, length: Int): String {
    if (length <= 0) return ""
    val first = u8(b, from)
    val skip = if (first >= 0x20) 0 else if (first == 0x10) 3 else 1
    if (length <= skip) return ""
    val charset = if (first == 0x15) Charsets.UTF_8 else Charsets.ISO_8859_1
    return String(b, from + skip, length - skip, charset).filter { !it.isISOControl() }.trim()
}

/** Service id to (name, scrambled), from the service description table of this multiplex. */
fun parseSdt(s: ByteArray): Map<Int, Pair<String, Boolean>> {
    if (u8(s, 0) != 0x42) return emptyMap()
    val out = mutableMapOf<Int, Pair<String, Boolean>>()
    var i = 11
    while (i + 5 <= s.size - 4) {
        val id = u16(s, i)
        val scrambled = u8(s, i + 3) and 0x10 != 0
        val end = minOf(i + 5 + u12(s, i + 3), s.size - 4)
        var d = i + 5
        var name = ""
        while (d + 2 <= end) {
            val size = u8(s, d + 1)
            if (u8(s, d) == 0x48 && d + 2 + size <= end && size >= 3) {
                val nameAt = d + 4 + u8(s, d + 3)
                if (nameAt < d + 2 + size) name = dvbText(s, nameAt + 1, minOf(u8(s, nameAt), d + 2 + size - nameAt - 1))
            }
            d += 2 + size
        }
        out[id] = name to scrambled
        i = end
    }
    return out
}

/** A one-program PAT, so the player sees only the chosen service. */
fun patPacket(program: Int, pmtPid: Int, counter: Int): ByteArray {
    val s = byteArrayOf(0, 0xB0.toByte(), 13, 0, 1, 0xC1.toByte(), 0, 0,
        (program shr 8).toByte(), program.toByte(), (0xE0 or (pmtPid shr 8)).toByte(), pmtPid.toByte())
    val crc = crc32Mpeg(s, s.size)
    val p = ByteArray(TS) { 0xFF.toByte() }
    byteArrayOf(0x47, 0x40, 0, (0x10 or (counter and 15)).toByte(), 0).copyInto(p)
    s.copyInto(p, 5)
    for (i in 0..3) p[17 + i] = (crc ushr (24 - 8 * i)).toByte()
    return p
}

class ProgramFilter(private val service: Service) {
    private var counter = 0
    private val wanted = (service.pids + service.pmtPid + 0x11).toSet()
    fun apply(p: ByteArray): ByteArray? = when {
        pidOf(p) == 0 -> if (u8(p, 1) and 0x40 != 0) patPacket(service.id, service.pmtPid, counter++) else null
        pidOf(p) in wanted -> p
        else -> null
    }
}

/** Talks to the separately installed "DVB-T Driver" app over its two local TCP ports. */
class DvbClient(controlPort: Int, transferPort: Int) : Closeable {
    private val control = Socket(InetAddress.getByName(null), controlPort).apply { soTimeout = 10_000 }
    private val transfer = Socket(InetAddress.getByName(null), transferPort)
    private val input = DataInputStream(control.getInputStream())
    private val output = DataOutputStream(control.getOutputStream())
    val packets = ArrayBlockingQueue<ByteArray>(20_000)
    @Volatile var closed = false
        private set

    init {
        thread(isDaemon = true) {
            try {
                val stream = DataInputStream(transfer.getInputStream().buffered(64 * 1024))
                while (!closed) {
                    val p = ByteArray(TS)
                    stream.readFully(p, 0, 1)
                    if (p[0] != 0x47.toByte()) continue // resynchronise
                    stream.readFully(p, 1, TS - 1)
                    if (!packets.offer(p)) { packets.poll(); packets.offer(p) }
                }
            } catch (_: IOException) {
            } finally { closed = true }
        }
    }

    @Synchronized
    private fun request(command: Int, vararg values: Long): LongArray {
        output.writeByte(command)
        output.writeByte(values.size)
        values.forEach { output.writeLong(it) }
        output.flush()
        input.readUnsignedByte()
        val reply = LongArray(input.readUnsignedByte()) { input.readLong() }
        if (reply.isEmpty() || reply[0] != 1L) throw IOException("The tuner rejected a command")
        return reply.copyOfRange(1, reply.size)
    }

    /** system: 0 is DVB-T, 1 is DVB-T2. */
    fun tune(frequency: Long, system: Int) { request(2, frequency, 8_000_000, system.toLong()) }
    fun hasLock() = request(3).getOrElse(7) { 0L } == 1L
    fun setPids(pids: Collection<Int>) { request(4, *pids.distinct().take(255).map { it.toLong() }.toLongArray()) }

    private fun collect(milliseconds: Long, each: (ByteArray) -> Boolean) {
        val end = System.currentTimeMillis() + milliseconds
        while (!closed && System.currentTimeMillis() < end) {
            val p = packets.poll(100, TimeUnit.MILLISECONDS) ?: continue
            if (each(p)) return
        }
    }

    /** Channels on one frequency, or an empty list if the tuner cannot lock. */
    fun scan(frequency: Long, system: Int, lockWait: Long = 3000): List<Service> {
        try { tune(frequency, system) } catch (e: IOException) { if (closed) throw e else return emptyList() }
        val end = System.currentTimeMillis() + lockWait
        while (!hasLock()) {
            if (System.currentTimeMillis() > end) return emptyList()
            Thread.sleep(200)
        }
        setPids(listOf(0, 0x11))
        packets.clear()
        var programs = emptyMap<Int, Int>()
        val patSections = Sections()
        collect(4000) { p ->
            if (pidOf(p) == 0) patSections.feed(p).forEach { programs = programs + parsePat(it) }
            programs.isNotEmpty()
        }
        if (programs.isEmpty()) return emptyList()
        setPids(listOf(0, 0x11) + programs.values)
        val readers = (programs.values + 0x11).associateWith { Sections() }
        val streams = mutableMapOf<Int, List<Int>>()
        val names = mutableMapOf<Int, Pair<String, Boolean>>()
        collect(6000) { p ->
            readers[pidOf(p)]?.feed(p)?.forEach { s ->
                if (pidOf(p) == 0x11) names.putAll(parseSdt(s))
                else parsePmt(s)?.let { if (programs[it.first] == pidOf(p)) streams[it.first] = it.second }
            }
            streams.size == programs.size && names.keys.containsAll(programs.keys)
        }
        return programs.mapNotNull { (id, pmt) ->
            val pids = streams[id] ?: return@mapNotNull null
            val name = names[id]?.first.orEmpty().ifEmpty { "Service $id" }
            Service(frequency, system, id, name, pmt, pids, names[id]?.second == true)
        }
    }

    fun select(service: Service) {
        tune(service.frequency, service.system)
        setPids(listOf(0, 0x11, service.pmtPid) + service.pids)
        packets.clear()
    }

    override fun close() {
        if (closed) return
        closed = true
        thread {
            runCatching { request(1) }
            runCatching { control.close() }
            runCatching { transfer.close() }
        }
    }
}
