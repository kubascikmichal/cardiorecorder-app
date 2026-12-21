package io.github.kubascikmichal.cardiorecorder

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onNodeWithTag
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Smoke test on emulator / tablet without headsets: the app starts, shows the disclaimer and the
 * BrainAccess source, finishes a search and says that nothing was found.
 * Streaming from real headsets is tested by hand on a tablet (the emulator has no real Bluetooth).
 */
@RunWith(AndroidJUnit4::class)
class MainScreenTest {
    @get:Rule
    val rule = createAndroidComposeRule<MainActivity>()

    @Test
    fun startsAndReportsNoDevicesWithoutHeadsets() {
        rule.onNodeWithTag("disclaimer").assertIsDisplayed()
        rule.onNodeWithTag("source_brainaccess").assertIsDisplayed()

        rule.waitUntil(timeoutMillis = 15_000) {
            rule.onAllNodesWithTag("noStreams").fetchSemanticsNodes().isNotEmpty()
        }
        rule.onNodeWithTag("noStreams").assertIsDisplayed()
    }
}
