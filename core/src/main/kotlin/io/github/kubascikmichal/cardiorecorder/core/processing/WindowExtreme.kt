package io.github.kubascikmichal.cardiorecorder.core.processing

/** Minimum or maximum over the last [size] values (monotonic deque, O(1) amortized). */
class WindowExtreme(private val size: Int, private val min: Boolean) {
    private val values = ArrayDeque<Pair<Long, Double>>()
    private var index = 0L

    fun add(x: Double) {
        while (values.isNotEmpty() && (if (min) values.last().second >= x else values.last().second <= x)) values.removeLast()
        values.addLast(index to x)
        while (values.first().first <= index - size) values.removeFirst()
        index++
    }

    val value: Double get() = values.firstOrNull()?.second ?: 0.0
}
