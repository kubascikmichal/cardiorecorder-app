package io.github.kubascikmichal.cardiorecorder.core

import io.github.kubascikmichal.cardiorecorder.core.battery.Battery
import io.github.kubascikmichal.cardiorecorder.core.battery.BatteryForecast
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The same cases as desktop `tests/test_battery.py`. */
class BatteryTest {
    /** Feeds a forecast; the first level is met in the middle of its percent. */
    private class Discharge(val forecast: BatteryForecast, start: Int) {
        var now = 0.0
        var level = start

        init {
            forecast.add(0.0, start, false)
        }

        /** [seconds] for each percent. */
        fun to(end: Int, seconds: Double): Discharge {
            while (level > end) {
                now += seconds
                level -= 1
                forecast.add(now, level, false)
            }
            return this
        }

        fun state(later: Double = 0.0) = forecast.state(now + later)
    }

    @Test
    fun firstDischargeGoesOnAsMeasured() {
        val d = Discharge(BatteryForecast(), 80).to(60, 300.0)
        assertEquals(Battery(60, false, 300), d.state())
        assertEquals(Battery(60, false, 270), d.state(60.0))
    }

    @Test
    fun noEstimateFromTooLittle() {
        assertNull(BatteryForecast().state(0.0))
        assertEquals(Battery(77), Discharge(BatteryForecast(), 80).to(77, 300.0).state())
        assertEquals(Battery(74), Discharge(BatteryForecast(), 80).to(74, 60.0).state())
    }

    @Test
    fun anOverdueDropMeansASlowerDrain() {
        val d = Discharge(BatteryForecast(), 80).to(60, 300.0)
        val one = d.state(3600.0)!!.minutesLeft!!
        val four = d.state(4 * 3600.0)!!.minutesLeft!!
        assertTrue(one in 241 until four)
    }

    @Test
    fun learnsTheCurveOfTheBattery() {
        // The last 20 % go three times as fast.
        val learned = Discharge(BatteryForecast(), 100).to(20, 300.0).to(1, 100.0).forecast.curve
        assertEquals(300.0, learned.getValue(50), 1e-9)
        assertEquals(100.0, learned.getValue(10), 1e-9)
        val again = Discharge(BatteryForecast(learned), 60)
        assertEquals(Battery(60, false, 210), again.state())
        // A straight line from here would promise 250 min.
        assertEquals(Battery(50, false, 180), again.to(50, 300.0).state())
        // Twice as slow today: the rest of the curve is stretched too.
        assertEquals(Battery(50, false, 360), Discharge(BatteryForecast(learned), 60).to(50, 600.0).state())
    }

    @Test
    fun aNewDischargeChangesTheCurveALittle() {
        val f = BatteryForecast(mapOf(50 to 300.0))
        Discharge(f, 52).to(49, 400.0)
        assertEquals(330.0, f.curve.getValue(50), 1e-9)
        f.interrupt()
        assertEquals(330.0, f.curve.getValue(50), 1e-9)
    }

    @Test
    fun chargingAndBreaksMeasureAnewButRemember() {
        val d = Discharge(BatteryForecast(), 80).to(60, 300.0)
        val f = d.forecast
        f.add(d.now + 1, 61, false) // noise
        assertEquals(Battery(60, false, 270), f.state(d.now + 1))
        f.add(d.now + 2, 60, true)
        assertEquals(Battery(60, true), f.state(d.now + 2))
        f.add(d.now + 900, 90, false)
        assertEquals(Battery(90, false, 450), f.state(d.now + 900))
        f.interrupt()
        assertNull(f.state(d.now + 900))
        f.add(d.now + 9000, 40, false)
        assertEquals(Battery(40, false, 180), f.state(d.now + 9000))
    }

    private fun alerts(d: Discharge, seconds: Double): List<Pair<Int, Int>> {
        val found = mutableListOf<Pair<Int, Int>>()
        var last = 0
        while (d.level > 1) {
            val s = d.to(d.level - 1, seconds).state()!!
            if (s.alert != last) {
                found += s.percent to s.alert
                last = s.alert
            }
        }
        return found
    }

    @Test
    fun alertsComeByPercentOrByTimeWhicheverIsFirst() {
        assertEquals(listOf(20 to 1, 10 to 2, 5 to 3), alerts(Discharge(BatteryForecast(), 50), 300.0))
        assertEquals(listOf(30 to 1, 15 to 2, 5 to 3), alerts(Discharge(BatteryForecast(), 99), 60.0))
    }

    @Test
    fun anAlertStaysUntilTheHeadsetIsCharged() {
        val d = Discharge(BatteryForecast(), 30).to(20, 300.0)
        d.forecast.add(d.now, 21, false)
        assertEquals(1, d.state()!!.alert)
        d.forecast.interrupt()
        d.forecast.add(d.now, 20, false)
        assertEquals(1, d.state()!!.alert)
        d.forecast.add(d.now, 20, true)
        d.forecast.add(d.now, 60, false)
        assertEquals(0, d.state()!!.alert)
    }
}
