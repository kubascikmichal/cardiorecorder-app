package io.github.kubascikmichal.cardiorecorder.core.recording

import java.io.BufferedInputStream
import java.io.ByteArrayOutputStream
import java.io.Closeable
import java.io.DataInputStream
import java.io.EOFException
import java.io.InputStream
import java.io.OutputStream
import java.io.StringReader
import java.nio.ByteBuffer
import java.nio.ByteOrder
import javax.xml.parsers.DocumentBuilderFactory
import org.w3c.dom.Element
import org.xml.sax.InputSource

/**
 * XDF 1.0 (https://github.com/sccn/xdf/wiki/Specifications):
 * the same kind of file LabRecorder writes, readable by pyxdf, MNE, EEGLAB and MoBILAB.
 *
 * Chunks: `[NumLengthBytes 1|4|8][Length][Tag u16][content]`, little-endian. Tags used:
 * 1 FileHeader, 2 StreamHeader, 3 Samples, 4 ClockOffset, 5 Boundary, 6 StreamFooter.
 */
object Xdf {
    const val TAG_FILE_HEADER = 1
    const val TAG_STREAM_HEADER = 2
    const val TAG_SAMPLES = 3
    const val TAG_CLOCK_OFFSET = 4
    const val TAG_BOUNDARY = 5
    const val TAG_STREAM_FOOTER = 6

    /** Fixed boundary-chunk UUID from the specification. */
    val BOUNDARY_UUID = byteArrayOf(
        0x43, 0xA5.toByte(), 0x46, 0xDC.toByte(), 0xCB.toByte(), 0xF5.toByte(), 0x41, 0x0F,
        0xB3.toByte(), 0x0E, 0xD5.toByte(), 0x46, 0x73, 0x83.toByte(), 0xCB.toByte(), 0xE4.toByte(),
    )

    fun escape(s: String) = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\"", "&quot;")
}

enum class ChannelFormat(val xdfName: String, val bytes: Int) {
    FLOAT32("float32", 4), DOUBLE64("double64", 8), INT8("int8", 1), INT16("int16", 2),
    INT32("int32", 4), INT64("int64", 8), STRING("string", 0);

    companion object {
        fun of(name: String) = entries.firstOrNull { it.xdfName == name }
    }
}

data class XdfChannel(val label: String, val unit: String = "", val type: String = "")

/** What an XDF stream header says about the stream. [descXml]: extra elements inside `<desc>`. */
data class XdfStreamInfo(
    val name: String,
    val type: String,
    val channelCount: Int,
    val nominalSrate: Double,
    val format: ChannelFormat,
    val sourceId: String,
    val channels: List<XdfChannel> = emptyList(),
    val descXml: String = "",
    val createdAt: Double = 0.0,
    val hostname: String = "",
) {
    fun headerXml(): String = buildString {
        append("<?xml version=\"1.0\"?><info>")
        append("<name>").append(Xdf.escape(name)).append("</name>")
        append("<type>").append(Xdf.escape(type)).append("</type>")
        append("<channel_count>").append(channelCount).append("</channel_count>")
        append("<nominal_srate>").append(nominalSrate).append("</nominal_srate>")
        append("<channel_format>").append(format.xdfName).append("</channel_format>")
        append("<source_id>").append(Xdf.escape(sourceId)).append("</source_id>")
        append("<version>1.1</version>")
        append("<created_at>").append(createdAt).append("</created_at>")
        append("<hostname>").append(Xdf.escape(hostname)).append("</hostname>")
        append("<desc>")
        if (channels.isNotEmpty()) {
            append("<channels>")
            channels.forEach {
                append("<channel><label>").append(Xdf.escape(it.label)).append("</label>")
                append("<unit>").append(Xdf.escape(it.unit)).append("</unit>")
                append("<type>").append(Xdf.escape(it.type)).append("</type></channel>")
            }
            append("</channels>")
        }
        append(descXml)
        append("</desc></info>")
    }

    companion object {
        fun parse(xml: String): XdfStreamInfo {
            val root = parseXml(xml)
            fun text(tag: String) = root.child(tag)?.textContent?.trim().orEmpty()
            val desc = root.child("desc")
            val channels = desc?.child("channels")?.children("channel")?.map {
                XdfChannel(it.child("label")?.textContent.orEmpty(), it.child("unit")?.textContent.orEmpty(), it.child("type")?.textContent.orEmpty())
            }.orEmpty()
            return XdfStreamInfo(
                name = text("name"),
                type = text("type"),
                channelCount = text("channel_count").toIntOrNull() ?: 0,
                nominalSrate = text("nominal_srate").toDoubleOrNull() ?: 0.0,
                format = ChannelFormat.of(text("channel_format")) ?: ChannelFormat.FLOAT32,
                sourceId = text("source_id"),
                channels = channels,
                createdAt = text("created_at").toDoubleOrNull() ?: 0.0,
                hostname = text("hostname"),
            )
        }
    }
}

internal fun parseXml(xml: String): Element {
    val f = DocumentBuilderFactory.newInstance()
    f.isNamespaceAware = false
    // No external entities (XXE). The JVM parser needs this switched off; Android's parser never
    // loads them and rejects these features, so they are applied where supported.
    runCatching { f.setFeature("http://xml.org/sax/features/external-general-entities", false) }
    runCatching { f.setFeature("http://xml.org/sax/features/external-parameter-entities", false) }
    return f.newDocumentBuilder().parse(InputSource(StringReader(xml))).documentElement
}

internal fun Element.children(tag: String): List<Element> {
    val out = ArrayList<Element>()
    var n = firstChild
    while (n != null) { if (n is Element && n.tagName == tag) out += n; n = n.nextSibling }
    return out
}

internal fun Element.child(tag: String): Element? = children(tag).firstOrNull()

/**
 * Streaming XDF writer. Not thread-safe: call it from one thread (the recorder's writer coroutine).
 * Every sample gets its own timestamp (seconds, the sources' common monotonic clock), so no
 * clock offsets are needed: all streams of one recording share the tablet clock.
 */
class XdfWriter(private val out: OutputStream, fileHeaderXml: String = DEFAULT_FILE_HEADER) : Closeable {
    private class Stats(var count: Long = 0, var first: Double = Double.NaN, var last: Double = Double.NaN) {
        val offsets = ArrayList<Pair<Double, Double>>()
    }

    private val streams = LinkedHashMap<Int, Pair<XdfStreamInfo, Stats>>()
    private var nextId = 1
    private var finished = false
    var bytesWritten = 0L
        private set

    init {
        write("XDF:".toByteArray(Charsets.US_ASCII))
        chunk(Xdf.TAG_FILE_HEADER, fileHeaderXml.toByteArray())
    }

    /** Writes the stream header; returns the stream id for [samples] / [markers]. */
    fun addStream(info: XdfStreamInfo): Int {
        val id = nextId++
        streams[id] = info to Stats()
        val xml = info.headerXml().toByteArray()
        chunk(Xdf.TAG_STREAM_HEADER, le(4).putInt(id).array() + xml)
        return id
    }

    /** Numeric samples, row-major `data[sample * channels + channel]`, written as float32. */
    fun samples(id: Int, timestamps: DoubleArray, data: FloatArray) {
        val (info, st) = streams.getValue(id)
        require(info.format == ChannelFormat.FLOAT32) { "stream $id is ${info.format}" }
        val n = timestamps.size
        if (n == 0) return
        val ch = info.channelCount
        require(data.size == n * ch) { "data ${data.size} != $n × $ch" }
        val count = varLen(n.toLong())
        val buf = le(4 + count.size + n * (9 + 4 * ch))
        buf.putInt(id).put(count)
        for (s in 0 until n) {
            buf.put(8).putDouble(timestamps[s])
            for (c in 0 until ch) buf.putFloat(data[s * ch + c])
        }
        chunk(Xdf.TAG_SAMPLES, buf.array())
        track(st, timestamps.first(), timestamps.last(), n)
    }

    /** One string per sample (single-channel string stream, e.g. markers). */
    fun markers(id: Int, timestamps: DoubleArray, values: List<String>) {
        val (info, st) = streams.getValue(id)
        require(info.format == ChannelFormat.STRING && info.channelCount == 1) { "stream $id is not a marker stream" }
        if (timestamps.isEmpty()) return
        val body = ByteArrayOutputStream()
        body.write(le(4).putInt(id).array())
        body.write(varLen(timestamps.size.toLong()))
        timestamps.forEachIndexed { i, t ->
            body.write(8)
            body.write(le(8).putDouble(t).array())
            val bytes = values[i].toByteArray()
            body.write(varLen(bytes.size.toLong()))
            body.write(bytes)
        }
        chunk(Xdf.TAG_SAMPLES, body.toByteArray())
        track(st, timestamps.first(), timestamps.last(), timestamps.size)
    }

    /**
     * Clock offset of stream [id] at [time] (s). All our streams share the tablet clock, so the
     * recorder writes 0 every few seconds: readers that synchronise clocks (pyxdf, LabRecorder
     * convention) expect these chunks.
     */
    fun clockOffset(id: Int, time: Double, offset: Double = 0.0) {
        val (_, st) = streams.getValue(id)
        st.offsets += time to offset
        chunk(Xdf.TAG_CLOCK_OFFSET, le(20).putInt(id).putDouble(time).putDouble(offset).array())
    }

    /** Boundary chunk: lets readers resynchronise in a damaged file. */
    fun boundary() = chunk(Xdf.TAG_BOUNDARY, Xdf.BOUNDARY_UUID)

    /** Writes the footers (first/last timestamp, sample count). Call once, then [close]. */
    fun finish() {
        if (finished) return
        finished = true
        streams.forEach { (id, v) ->
            val st = v.second
            val xml = "<?xml version=\"1.0\"?><info><first_timestamp>${st.first.orZero()}</first_timestamp>" +
                "<last_timestamp>${st.last.orZero()}</last_timestamp><sample_count>${st.count}</sample_count>" +
                "<clock_offsets>" + st.offsets.joinToString("") { (t, o) -> "<offset><time>$t</time><value>$o</value></offset>" } +
                "</clock_offsets></info>"
            chunk(Xdf.TAG_STREAM_FOOTER, le(4).putInt(id).array() + xml.toByteArray())
        }
        out.flush()
    }

    fun flush() = out.flush()

    override fun close() {
        finish()
        out.close()
    }

    private fun track(st: Stats, first: Double, last: Double, n: Int) {
        if (st.first.isNaN()) st.first = first
        st.last = last
        st.count += n
    }

    private fun chunk(tag: Int, content: ByteArray) {
        val len = 2L + content.size
        write(varLen(len))
        write(le(2).putShort(tag.toShort()).array())
        write(content)
    }

    private fun write(b: ByteArray) {
        out.write(b)
        bytesWritten += b.size
    }

    private fun Double.orZero() = if (isNaN()) 0.0 else this

    companion object {
        const val DEFAULT_FILE_HEADER = "<?xml version=\"1.0\"?><info><version>1.0</version></info>"

        private fun le(size: Int): ByteBuffer = ByteBuffer.allocate(size).order(ByteOrder.LITTLE_ENDIAN)

        /** `[NumLengthBytes][value]` with the smallest of 1, 4, 8 bytes. */
        fun varLen(v: Long): ByteArray = when {
            v < 0x100 -> byteArrayOf(1, v.toByte())
            v <= 0xFFFFFFFFL -> byteArrayOf(4) + le(4).putInt(v.toInt()).array()
            else -> byteArrayOf(8) + le(8).putLong(v).array()
        }
    }
}

/** One stream read from a file: numeric data (row-major) or strings, with per-sample timestamps. */
class XdfStream(
    val id: Int,
    val info: XdfStreamInfo,
    val headerXml: String,
    val footerXml: String?,
    val timestamps: DoubleArray,
    /** Numeric streams: `data[sample * channelCount + channel]`; empty for string streams. */
    val data: FloatArray,
    /** String streams: one entry per sample and channel; empty for numeric streams. */
    val strings: List<String>,
) {
    val sampleCount: Int get() = timestamps.size

    /** `<desc>` of the header, for app-specific metadata (ECG lead, …). */
    val desc: Element? get() = runCatching { parseXml(headerXml).child("desc") }.getOrNull()
}

class XdfFile(val fileHeaderXml: String, val streams: List<XdfStream>, val truncated: Boolean)

/**
 * Reads a whole XDF file into memory. Tolerant: a file cut short (app killed while recording)
 * is read up to the last complete chunk and reported as [XdfFile.truncated].
 * Missing per-sample timestamps are extrapolated from the previous one and the nominal rate.
 */
object XdfReader {
    private class Builder(val id: Int, val info: XdfStreamInfo, val headerXml: String) {
        var footer: String? = null
        var ts = DoubleArray(1024)
        var n = 0
        var data = FloatArray(1024)
        var dn = 0
        val strings = ArrayList<String>()
        var last = Double.NaN

        fun time(t: Double) {
            if (n == ts.size) ts = ts.copyOf(ts.size * 2)
            ts[n++] = t
            last = t
        }

        fun value(v: Float) {
            if (dn == data.size) data = data.copyOf(data.size * 2)
            data[dn++] = v
        }

        fun build() = XdfStream(id, info, headerXml, footer, ts.copyOf(n), data.copyOf(dn), strings)
    }

    fun read(input: InputStream): XdfFile {
        val inp = DataInputStream(BufferedInputStream(input, 1 shl 16))
        val magic = ByteArray(4)
        inp.readFully(magic)
        require(String(magic, Charsets.US_ASCII) == "XDF:") { "not an XDF file" }
        val streams = LinkedHashMap<Int, Builder>()
        var fileHeader = ""
        var truncated = false
        while (true) {
            val lenBytes = inp.read()
            if (lenBytes < 0) break
            try {
                val len = readUInt(inp, lenBytes)
                val content = ByteArray((len - 2).toInt())
                val tag = java.lang.Short.reverseBytes(inp.readShort()).toInt() and 0xFFFF
                inp.readFully(content)
                val b = ByteBuffer.wrap(content).order(ByteOrder.LITTLE_ENDIAN)
                when (tag) {
                    Xdf.TAG_FILE_HEADER -> fileHeader = String(content)
                    Xdf.TAG_STREAM_HEADER -> {
                        val id = b.int
                        val xml = String(content, 4, content.size - 4)
                        streams[id] = Builder(id, XdfStreamInfo.parse(xml), xml)
                    }
                    Xdf.TAG_SAMPLES -> streams[b.int]?.let { readSamples(b, it) }
                    Xdf.TAG_STREAM_FOOTER -> {
                        val id = b.int
                        streams[id]?.footer = String(content, 4, content.size - 4)
                    }
                    else -> {} // clock offsets, boundaries: not needed (one clock)
                }
            } catch (e: EOFException) {
                truncated = true
                break
            } catch (e: java.nio.BufferUnderflowException) {
                truncated = true
                break
            }
        }
        return XdfFile(fileHeader, streams.values.map { it.build() }, truncated)
    }

    private fun readUInt(inp: DataInputStream, bytes: Int): Long = when (bytes) {
        1 -> inp.readUnsignedByte().toLong()
        4 -> Integer.reverseBytes(inp.readInt()).toLong() and 0xFFFFFFFFL
        8 -> java.lang.Long.reverseBytes(inp.readLong())
        else -> throw EOFException("bad length size $bytes")
    }

    private fun varLen(b: ByteBuffer): Long = when (val k = b.get().toInt()) {
        1 -> (b.get().toInt() and 0xFF).toLong()
        4 -> b.int.toLong() and 0xFFFFFFFFL
        8 -> b.long
        else -> throw EOFException("bad length size $k")
    }

    private fun readSamples(b: ByteBuffer, s: Builder) {
        val n = varLen(b).toInt()
        val ch = s.info.channelCount
        val dt = if (s.info.nominalSrate > 0) 1 / s.info.nominalSrate else 0.0
        repeat(n) {
            val t = if (b.get().toInt() == 8) b.double else (if (s.last.isNaN()) 0.0 else s.last + dt)
            s.time(t)
            when (s.info.format) {
                ChannelFormat.FLOAT32 -> repeat(ch) { s.value(b.float) }
                ChannelFormat.DOUBLE64 -> repeat(ch) { s.value(b.double.toFloat()) }
                ChannelFormat.INT8 -> repeat(ch) { s.value(b.get().toFloat()) }
                ChannelFormat.INT16 -> repeat(ch) { s.value(b.short.toFloat()) }
                ChannelFormat.INT32 -> repeat(ch) { s.value(b.int.toFloat()) }
                ChannelFormat.INT64 -> repeat(ch) { s.value(b.long.toFloat()) }
                ChannelFormat.STRING -> repeat(ch) {
                    val len = varLen(b).toInt()
                    val bytes = ByteArray(len)
                    b.get(bytes)
                    s.strings += String(bytes)
                }
            }
        }
    }
}
