package dev.party.app

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Build
import android.widget.Toast
import com.facebook.react.ReactPackage
import com.facebook.react.bridge.Arguments
import com.facebook.react.bridge.NativeModule
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import com.facebook.react.modules.core.DeviceEventManagerModule
import com.facebook.react.uimanager.ViewManager
import dev.party.app.widget.WidgetModule
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest

/**
 * Party installs its own updates from the Party server (`/releases/android/...`), the
 * way Gus and Loopland do (Loopland's SelfUpdate.kt).
 *
 * PackageInstaller with USER_ACTION_NOT_REQUIRED (Android 12+) rather than opening the
 * APK: an app updating ITSELF then needs no dialog, after at most one confirmation the
 * first time (while adb or a file manager is still the installer of record).
 *
 * Two steps: `download` fetches the APK with the server's token, reporting progress as
 * `SelfUpdateProgress` events, and checks its sha256; `install` commits it. The install
 * ends this process; UpdatedReceiver opens Party again afterwards.
 */
object SelfUpdate {
    private fun apk(ctx: Context) = File(ctx.cacheDir, "update.apk")

    /** Left by `install`, so the app reopens only after an update that was asked for. */
    fun relaunchMarker(ctx: Context) = File(ctx.filesDir, "relaunch-after-update")

    fun versionCode(ctx: Context): Long {
        val info = ctx.packageManager.getPackageInfo(ctx.packageName, 0)
        return if (Build.VERSION.SDK_INT >= 28) info.longVersionCode
        else @Suppress("DEPRECATION") info.versionCode.toLong()
    }

    fun versionName(ctx: Context): String =
        ctx.packageManager.getPackageInfo(ctx.packageName, 0).versionName ?: ""

    /** Blocking; off the main thread. Throws on a failed download or a sha256 mismatch. */
    fun download(ctx: Context, url: String, token: String, sha256: String, progress: (Long, Long) -> Unit) {
        val tmp = File(ctx.cacheDir, "update.apk.part")
        val digest = MessageDigest.getInstance("SHA-256")
        val conn = URL(url).openConnection() as HttpURLConnection
        conn.connectTimeout = 15_000
        conn.readTimeout = 60_000
        if (token.isNotEmpty()) conn.setRequestProperty("Authorization", "Bearer $token")
        try {
            if (conn.responseCode != 200) error("HTTP ${conn.responseCode}")
            val total = conn.contentLengthLong
            var done = 0L
            var last = 0L
            conn.inputStream.use { input ->
                tmp.outputStream().use { output ->
                    val buf = ByteArray(64 * 1024)
                    while (true) {
                        val n = input.read(buf)
                        if (n < 0) break
                        digest.update(buf, 0, n)
                        output.write(buf, 0, n)
                        done += n
                        if (done - last > 256 * 1024) {
                            last = done
                            progress(done, total)
                        }
                    }
                }
            }
            progress(done, total)
        } finally {
            conn.disconnect()
        }
        val got = digest.digest().joinToString("") { "%02x".format(it) }
        if (sha256.isNotEmpty() && !got.equals(sha256, ignoreCase = true)) {
            tmp.delete()
            error("The download did not match its checksum")
        }
        if (!tmp.renameTo(apk(ctx))) error("Could not move the download into place")
    }

    fun install(ctx: Context) {
        val file = apk(ctx)
        if (!file.isFile) error("Nothing downloaded")
        val installer = ctx.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        params.setAppPackageName(ctx.packageName)
        if (Build.VERSION.SDK_INT >= 31) {
            params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        }
        val id = installer.createSession(params)
        installer.openSession(id).use { session ->
            session.openWrite("party.apk", 0, file.length()).use { out ->
                file.inputStream().use { it.copyTo(out) }
                session.fsync(out)
            }
            relaunchMarker(ctx).writeText("1")
            // MUTABLE: the installer writes the status into this intent's extras.
            val pending = PendingIntent.getBroadcast(
                ctx, id, Intent(ctx, InstallResultReceiver::class.java),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE,
            )
            session.commit(pending.intentSender)
        }
    }
}

/** What the JavaScript side calls: `NativeModules.SelfUpdate` (src/selfUpdate.ts). */
class SelfUpdateModule(private val ctx: ReactApplicationContext) : ReactContextBaseJavaModule(ctx) {
    override fun getName() = "SelfUpdate"

    @ReactMethod
    fun versionCode(promise: Promise) {
        promise.resolve(SelfUpdate.versionCode(ctx).toDouble())
    }

    @ReactMethod
    fun versionName(promise: Promise) {
        promise.resolve(SelfUpdate.versionName(ctx))
    }

    @ReactMethod
    fun download(url: String, token: String, sha256: String, promise: Promise) {
        Thread {
            try {
                SelfUpdate.download(ctx, url, token, sha256) { done, total ->
                    val ev = Arguments.createMap()
                    ev.putDouble("done", done.toDouble())
                    ev.putDouble("total", total.toDouble())
                    ctx.getJSModule(DeviceEventManagerModule.RCTDeviceEventEmitter::class.java)
                        .emit("SelfUpdateProgress", ev)
                }
                promise.resolve(true)
            } catch (e: Exception) {
                promise.reject("download", e.message, e)
            }
        }.start()
    }

    @ReactMethod
    fun install(promise: Promise) {
        try {
            SelfUpdate.install(ctx)
            promise.resolve(true)
        } catch (e: Exception) {
            promise.reject("install", e.message, e)
        }
    }

    // For NativeEventEmitter.
    @ReactMethod
    fun addListener(eventName: String) {}

    @ReactMethod
    fun removeListeners(count: Double) {}
}

class PartyPackage : ReactPackage {
    override fun createNativeModules(ctx: ReactApplicationContext): List<NativeModule> =
        listOf(SelfUpdateModule(ctx), ReceiveContentModule(ctx), WidgetModule(ctx))

    override fun createViewManagers(ctx: ReactApplicationContext): List<ViewManager<*, *>> =
        emptyList()
}

/** Where PackageInstaller reports back. SUCCESS does not arrive: the install ends us. */
class InstallResultReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        when (val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, -999)) {
            // The one-time confirmation, the first time another app is installer of record.
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                val confirm = if (Build.VERSION.SDK_INT >= 33) {
                    intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
                } else {
                    @Suppress("DEPRECATION") intent.getParcelableExtra(Intent.EXTRA_INTENT)
                }
                confirm?.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)?.let(ctx::startActivity)
            }
            PackageInstaller.STATUS_SUCCESS -> {}
            else -> {
                SelfUpdate.relaunchMarker(ctx).delete()
                val msg = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)
                Toast.makeText(ctx, "Party update failed ($status): $msg", Toast.LENGTH_LONG).show()
            }
        }
    }
}

/** MY_PACKAGE_REPLACED: the new build is in; reopen Party if the update was asked for. */
class UpdatedReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_MY_PACKAGE_REPLACED) return
        if (!SelfUpdate.relaunchMarker(ctx).delete()) return
        try {
            ctx.startActivity(Intent(ctx, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        } catch (e: Exception) {
            // Android may refuse a start from the background; Party opens on the next tap.
        }
    }
}
