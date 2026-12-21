package io.github.kubascikmichal.cardiorecorder

import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performSemanticsAction
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Phones only (window narrower than 600 dp; skipped on tablets): an example recording opens on the
 * whole screen instead of beside the list, and Back returns to the list.
 */
@RunWith(AndroidJUnit4::class)
class PhoneLayoutTest {
    @get:Rule
    val rule = createAndroidComposeRule<MainActivity>()

    @Test
    fun recordingOpensOnTheWholeScreenAndBackReturnsToTheList() {
        val config = InstrumentationRegistry.getInstrumentation().targetContext.resources.configuration
        assumeTrue(config.screenWidthDp < 600)
        rule.onNodeWithTag("disclaimer").assertExists()
        // Its own click action: the tab may be scrolled off a phone screen, and performScrollTo on the
        // scrolling tab row never returns.
        rule.onNodeWithTag("tab_RECORDINGS").performSemanticsAction(SemanticsActions.OnClick)
        rule.waitUntil(timeoutMillis = 60_000) { rule.onAllNodesWithTag("recItem").fetchSemanticsNodes().isNotEmpty() }

        rule.onAllNodesWithTag("recItem")[0].performClick()
        rule.waitUntil(timeoutMillis = 10_000) { rule.onAllNodesWithTag("recItem").fetchSemanticsNodes().isEmpty() }

        rule.runOnUiThread { rule.activity.onBackPressedDispatcher.onBackPressed() }
        rule.waitUntil(timeoutMillis = 10_000) { rule.onAllNodesWithTag("recItem").fetchSemanticsNodes().isNotEmpty() }
    }
}
