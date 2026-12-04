package com.agally.sensortv

import android.net.Uri
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.datasource.BaseDataSource
import androidx.media3.datasource.DataSource
import androidx.media3.datasource.DataSpec
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.exoplayer.source.ProgressiveMediaSource
import java.io.IOException
import java.util.concurrent.TimeUnit

/** Feeds the chosen service's packets from the tuner to the player. */
class DvbDataSource(private val client: DvbClient, private val service: Service) : BaseDataSource(false) {
    private val filter = ProgramFilter(service)
    private var packet: ByteArray? = null
    private var offset = 0
    private var uri: Uri? = null

    override fun open(dataSpec: DataSpec): Long {
        uri = dataSpec.uri
        transferInitializing(dataSpec)
        transferStarted(dataSpec)
        return C.LENGTH_UNSET.toLong()
    }

    override fun read(buffer: ByteArray, offset: Int, length: Int): Int {
        if (length == 0) return 0
        var current = packet
        val end = System.currentTimeMillis() + 8000
        while (current == null) {
            if (client.closed) return C.RESULT_END_OF_INPUT
            if (System.currentTimeMillis() > end) throw IOException("No data from the tuner")
            current = client.packets.poll(200, TimeUnit.MILLISECONDS)?.let { filter.apply(it) }
            this.offset = 0
        }
        val count = minOf(length, TS - this.offset)
        current.copyInto(buffer, offset, this.offset, this.offset + count)
        this.offset += count
        packet = if (this.offset < TS) current else null
        bytesTransferred(count)
        return count
    }

    override fun getUri() = uri
    override fun close() {
        if (uri != null) { uri = null; transferEnded() }
        packet = null
    }
}

fun dvbSource(client: DvbClient, service: Service): MediaSource =
    ProgressiveMediaSource.Factory(DataSource.Factory { DvbDataSource(client, service) })
        .createMediaSource(MediaItem.Builder().setUri("dvb://live/${service.id}").setMimeType(MimeTypes.VIDEO_MP2T).build())
