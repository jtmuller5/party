package dev.party.app

import com.facebook.react.ReactActivity
import dev.party.app.widget.ProjectsWidget
import com.facebook.react.ReactActivityDelegate
import com.facebook.react.defaults.DefaultNewArchitectureEntryPoint.fabricEnabled
import com.facebook.react.defaults.DefaultReactActivityDelegate

class MainActivity : ReactActivity() {

  override fun onStop() {
    super.onStop()
    ProjectsWidget.left(applicationContext)
  }

  override fun getMainComponentName(): String = "Party"

  /**
   * Back on the first screen moves the app to the background instead of switching off
   * React Native's back callback for good (Loopland's fix, 2026-11-23): with targetSdk 36
   * that callback is how a back press reaches JS, and once it is off every back after the
   * app is reopened would close it from any page.
   */
  override fun invokeDefaultOnBackPressed() {
    if (isTaskRoot) moveTaskToBack(true) else finish()
  }

  override fun createReactActivityDelegate(): ReactActivityDelegate =
      DefaultReactActivityDelegate(this, mainComponentName, fabricEnabled)
}
