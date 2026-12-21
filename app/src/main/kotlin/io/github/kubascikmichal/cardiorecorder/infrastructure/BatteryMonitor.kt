package io.github.kubascikmichal.cardiorecorder.infrastructure

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.core.content.edit
import io.github.kubascikmichal.cardiorecorder.MainActivity
import io.github.kubascikmichal.cardiorecorder.R
import io.github.kubascikmichal.cardiorecorder.core.application.HeadsetBatteries
import io.github.kubascikmichal.cardiorecorder.core.battery.Battery
import io.github.kubascikmichal.cardiorecorder.core.battery.BatteryForecast
import io.github.kubascikmichal.cardiorecorder.core.battery.BatteryReport
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import org.json.JSONObject

/**
 * Measures the battery of every connected headset for as long as the app runs, whatever screen is
 * open, and learns each headset's battery curve (kept on the tablet). Quiet, except for a
 * notification when a headset reaches one of [BatteryForecast.ALERTS]: 20, 10 and 5 %, or 30, 15
 * and 5 minutes before it runs out. The same as desktop `infrastructure/brainaccess/source.py`.
 */
class BatteryMonitor(
    private val context: Context,
    private val scope: CoroutineScope,
    private val clock: () -> Double = { System.nanoTime() / 1e9 },
) {
    private val prefs = context.getSharedPreferences("battery_curves", Context.MODE_PRIVATE)
    private val forecasts = HashMap<String, BatteryForecast>()
    private val connected = LinkedHashSet<String>()
    private val leftAt = HashMap<String, Double>()
    private val alerted = HashMap<String, Int>()
    private val _batteries = MutableStateFlow<Map<String, Battery>>(emptyMap())

    /** Connected headsets by name. */
    val batteries: StateFlow<Map<String, Battery>> = _batteries.asStateFlow()

    private var job: Job? = null

    fun watch(source: HeadsetBatteries?) {
        job?.cancel()
        if (source == null) return
        job = scope.launch {
            launch { source.batteryReports().collect(::report) }
            while (true) {
                delay(REFRESH_MS) // the time left goes down between the reports too
                refresh()
            }
        }
    }

    @Synchronized
    fun report(r: BatteryReport) {
        val now = clock()
        val forecast = forecasts.getOrPut(r.headset) { BatteryForecast(load(r.headset)) }
        val percent = r.percent
        if (percent == null || percent <= 0) { // 0 also means "not reported yet"
            if (percent == null && connected.remove(r.headset)) leftAt[r.headset] = now
        } else {
            if (connected.add(r.headset) && now - (leftAt[r.headset] ?: Double.NEGATIVE_INFINITY) > BREAK_S) {
                forecast.interrupt()
            }
            val before = forecast.curve
            forecast.add(now, percent, r.charging)
            val curve = forecast.curve
            if (curve != before) save(r.headset, curve)
        }
        refresh()
    }

    @Synchronized
    private fun refresh() {
        val now = clock()
        val states = connected.mapNotNull { name -> forecasts[name]?.state(now)?.let { name to it } }.toMap()
        for ((name, battery) in states) {
            if (battery.alert > (alerted[name] ?: 0)) notify(name, battery)
            alerted[name] = battery.alert
        }
        _batteries.value = states
    }

    private fun load(headset: String): Map<Int, Double> = runCatching {
        val o = JSONObject(prefs.getString(headset, null) ?: return emptyMap())
        o.keys().asSequence().mapNotNull { k -> k.toIntOrNull()?.takeIf { it in 1..100 }?.let { it to o.getDouble(k) } }
            .filter { (_, s) -> s > 0 && s.isFinite() }.toMap()
    }.getOrDefault(emptyMap())

    private fun save(headset: String, curve: Map<Int, Double>) {
        val o = JSONObject()
        curve.toSortedMap().forEach { (k, s) -> o.put(k.toString(), Math.round(s * 10) / 10.0) }
        prefs.edit { putString(headset, o.toString()) }
    }

    private fun notify(headset: String, battery: Battery) {
        val allowed = Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU ||
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED
        if (!allowed) return
        context.getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL, context.getString(R.string.battery_channel), NotificationManager.IMPORTANCE_HIGH),
        )
        val open = PendingIntent.getActivity(
            context, 0, Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE,
        )
        val notification = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_lock_idle_low_battery)
            .setContentTitle(context.getString(R.string.battery_low_title))
            .setContentText(batteryLow(context, headset, battery))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setAutoCancel(true)
            .setContentIntent(open)
            .build()
        NotificationManagerCompat.from(context).notify(headset.hashCode(), notification)
    }

    private companion object {
        const val CHANNEL = "battery"
        const val REFRESH_MS = 30_000L

        /** After a longer break the battery's drain is measured anew. */
        const val BREAK_S = 120.0
    }
}

/** "Battery: 64 % · about 3 h 30 min left" */
fun batteryText(context: Context, b: Battery): String {
    val text = context.getString(R.string.battery_percent, b.percent)
    val left = b.minutesLeft
    val more = when {
        b.charging -> context.getString(R.string.battery_charging)
        left == null -> context.getString(R.string.battery_measuring)
        else -> context.getString(R.string.battery_left, duration(context, left))
    }
    return "$text · $more"
}

/** "BA EXG8 001: battery 10 %, about 25 min left" */
fun batteryLow(context: Context, headset: String, b: Battery): String {
    val text = context.getString(R.string.battery_low_text, headset, b.percent)
    val left = b.minutesLeft ?: return text
    return text + ", " + context.getString(R.string.battery_left, duration(context, left))
}

private fun duration(context: Context, minutes: Int): String = when {
    minutes < 5 -> context.getString(R.string.battery_less_5)
    minutes < 60 -> context.getString(R.string.battery_min, minutes)
    minutes % 60 != 0 -> context.getString(R.string.battery_h_min, minutes / 60, minutes % 60)
    else -> context.getString(R.string.battery_h, minutes / 60)
}
