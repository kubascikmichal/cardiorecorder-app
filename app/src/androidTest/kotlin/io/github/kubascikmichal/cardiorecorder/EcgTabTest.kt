package io.github.kubascikmichal.cardiorecorder

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Without a headset, the ECG tab says what is missing. */
@RunWith(AndroidJUnit4::class)
class EcgTabTest {
    @get:Rule
    val rule = createAndroidComposeRule<MainActivity>()

    @Test
    fun ecgTabExplainsWhatIsMissing() {
        rule.onNodeWithTag("tab_ECG").performClick()
        rule.onNodeWithTag("ecgNoDevice").assertIsDisplayed()
        rule.onNodeWithTag("ecgStart").assertIsNotEnabled()
    }
}
