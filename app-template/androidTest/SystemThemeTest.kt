package com.gernalix.qa

import android.content.res.Configuration
import android.graphics.Color
import android.os.Build
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.Until
import com.gernalix.common.settings.SettingsActivity
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

/** Check what the window actually drew as well as Android's current configuration. */
@RunWith(AndroidJUnit4::class)
class SystemThemeTest {
    @Test fun followsSystemPaletteAndTextSize() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val args = InstrumentationRegistry.getArguments()
        val context = instrumentation.targetContext
        require(context.packageName.endsWith(".qa") && args.getString("synthetic") == "true")
        require(Build.HARDWARE in setOf("ranchu", "goldfish") || Build.MODEL.contains("sdk", true))
        val dark = args.getString("theme") == "dark"
        val device = UiDevice.getInstance(instrumentation)
        ActivityScenario.launch(SettingsActivity::class.java).use { scenario ->
            assertTrue(device.wait(Until.hasObject(By.text("Data setup guide")), 20000))
            scenario.onActivity { activity ->
                val config = activity.resources.configuration
                assertEquals(dark, config.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES)
                if (dark) {
                    assertEquals(1.3f, config.fontScale, 0.02f)
                    assertTrue(config.screenWidthDp in 310..320)
                }
            }
            device.waitForIdle(2000)
            assertEquals(context.packageName, device.currentPackageName)
            val frame = requireNotNull(instrumentation.uiAutomation.takeScreenshot())
            val bitmap = requireNotNull(frame.copy(android.graphics.Bitmap.Config.ARGB_8888, false))
            frame.recycle()
            try {
                var dim = 0
                var count = 0
                for (y in bitmap.height / 8 until bitmap.height * 7 / 8 step 12) {
                    for (x in bitmap.width / 12 until bitmap.width * 11 / 12 step 12) {
                        val rgb = bitmap.getPixel(x, y)
                        if (Color.red(rgb) + Color.green(rgb) + Color.blue(rgb) < 384) dim++
                        count++
                    }
                }
                assertTrue("Unexpected surface luminance", if (dark) dim * 2 > count else dim * 2 < count)
            } finally { bitmap.recycle() }
        }
    }
}
