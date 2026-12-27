package dev.party.app.notify

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.Uri
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.os.SystemClock
import android.provider.Settings
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import dev.party.app.MainActivity
import dev.party.app.R
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/**
 * NOTIFICATIONS WITH THE APP CLOSED (2026-12-27): a party that stopped or is stuck, a question,
 * an update, a loop's run. A foreground service holds ONE connection to your own server,
 * `GET /notifications/stream?after=<last_id>`, and shows each line as it comes. No Firebase:
 * nothing goes through anybody else. `last_id` is kept, so what was written while the phone was
 * away arrives when it is back, and nothing arrives twice.
 *
 * The phone is woken by a notification, or by the server's beat every 10 minutes, which tells
 * a dead connection from a quiet one.
 *
 * CHANNELS. Android fixes a channel's importance once it exists on a phone: changing one takes
 * a new id. What went wrong is apart from the rest, so either can be silenced by itself.
 *
 * `specialUse`, not `dataSync`: Android 15 stops the latter after 6 hours a day, and does not
 * start it after a restart of the phone.
 */
object PartyWatch {
    const val TAG = "PartyWatch"
    const val SERVICE_CHANNEL = "party_service"
    const val TROUBLE_CHANNEL = "party_trouble"
    const val NEWS_CHANNEL = "party_news"
    const val SERVICE_ID = 1
    const val NOTE_TAG = "party_note"
    private const val PREFS = "party_watch"

    data class Server(val url: String, val token: String)

    private fun prefs(ctx: Context) = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun server(ctx: Context): Server? =
        prefs(ctx).let { p -> p.getString("url", null)?.let { Server(it, p.getString("token", "") ?: "") } }

    /** The server the app is on, null for none. Another server counts its notifications from its own start. */
    fun connect(ctx: Context, url: String?, token: String?) {
        val was = server(ctx)
        if (was == url?.let { Server(it, token ?: "") }) return
        prefs(ctx).edit().apply {
            if (was?.url != url) remove("last_id")
            if (url == null) remove("url").remove("token") else putString("url", url).putString("token", token ?: "")
        }.commit()
        stop(ctx)
    }

    fun lastId(ctx: Context): Long? = prefs(ctx).let { if (it.contains("last_id")) it.getLong("last_id", 0) else null }

    /** Only for [of]: a connection to the server before must not move this one's place. */
    @Synchronized
    fun setLastId(ctx: Context, of: Server, id: Long) {
        if (server(ctx)?.url == of.url) prefs(ctx).edit().putLong("last_id", id).apply()
    }

    /**
     * Start it, or make sure that it runs. Android may refuse that from the background, which
     * must not take the app down. Without the permission to notify there is nothing to watch for.
     */
    fun start(ctx: Context): Boolean {
        if (server(ctx) == null || !NotificationManagerCompat.from(ctx).areNotificationsEnabled()) return false
        return try {
            ContextCompat.startForegroundService(ctx, Intent(ctx, PartyWatcherService::class.java))
            true
        } catch (e: Exception) {
            Log.w(TAG, "start refused: ${e.message}")
            false
        }
    }

    fun stop(ctx: Context) {
        runCatching { ctx.stopService(Intent(ctx, PartyWatcherService::class.java)) }
    }

    fun channels(ctx: Context) {
        if (Build.VERSION.SDK_INT < 26) return
        val nm = ctx.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(
            NotificationChannel(TROUBLE_CHANNEL, "Stopped or stuck", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "A party that stopped or is stuck, and a run that failed"
            },
        )
        nm.createNotificationChannel(
            NotificationChannel(NEWS_CHANNEL, "Questions and updates", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "Questions for you, finished steps, and loop runs"
            },
        )
        nm.createNotificationChannel(
            NotificationChannel(SERVICE_CHANNEL, "Background service", NotificationManager.IMPORTANCE_MIN).apply {
                description = "Android requires this while Party watches for notifications"
                lockscreenVisibility = Notification.VISIBILITY_SECRET
                setShowBadge(false)
            },
        )
    }

    /** `party://note/<loop_id>?name=…&chat=…`: what a tap opens (src/deepLinks.ts). */
    fun link(loopId: String, name: String, chatId: String): Uri =
        Uri.Builder().scheme("party").authority("note").appendPath(loopId)
            .appendQueryParameter("name", name)
            .appendQueryParameter("chat", chatId)
            .build()
}

class PartyWatcherService : Service() {
    /** One for each thread: a service started again must not wake the thread it replaced. */
    private class Watch(val server: PartyWatch.Server) {
        @Volatile var on = true
        @Volatile var open: HttpURLConnection? = null
        lateinit var thread: Thread
    }

    private var watch: Watch? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        PartyWatch.channels(this)
        try {
            ServiceCompat.startForeground(
                this, PartyWatch.SERVICE_ID, serviceNotification(),
                if (Build.VERSION.SDK_INT >= 34) ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0,
            )
        } catch (e: Exception) {
            Log.w(PartyWatch.TAG, "startForeground refused: ${e.message}")   // the next launch tries again
            stopSelf()
            return START_NOT_STICKY
        }
        val server = PartyWatch.server(this)
        if (server == null) {
            stopSelf()
            return START_NOT_STICKY
        }
        if (watch?.server != server || watch?.thread?.isAlive != true) {
            end()
            watch = Watch(server).also { w ->
                w.thread = Thread({ run(w) }, "party-watch").apply {
                    isDaemon = true
                    start()
                }
            }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        end()
        super.onDestroy()
    }

    private fun end() {
        val w = watch ?: return
        watch = null
        w.on = false
        w.thread.interrupt()
        // An interrupt does not end a read that waits; closing the connection does.
        w.open?.let { c -> Thread { runCatching { c.disconnect() } }.start() }
    }

    private fun serviceNotification(): Notification {
        val tap = PendingIntent.getActivity(this, 0, packageManager.getLaunchIntentForPackage(packageName), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        return NotificationCompat.Builder(this, PartyWatch.SERVICE_CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_party)
            .setContentTitle("Watching for notifications")
            .setContentIntent(tap)
            .setOngoing(true)
            .setShowWhen(false)
            .setPriority(NotificationCompat.PRIORITY_MIN)
            .setVisibility(NotificationCompat.VISIBILITY_SECRET)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_DEFERRED)
            .build()
    }

    /** Hold the stream, show, remember. A server out of reach is tried again after 5 s, then up to a minute. */
    private fun run(w: Watch) {
        var wait = WAIT_MIN
        while (w.on) {
            val started = SystemClock.elapsedRealtime()
            try {
                val after = PartyWatch.lastId(this)
                // Never here before: from now on, not everything there ever was.
                if (after == null) PartyWatch.setLastId(this, w.server, newest(w)) else stream(w, after)
                wait = WAIT_MIN
                if (after != null && SystemClock.elapsedRealtime() - started < 1_000) Thread.sleep(WAIT_MIN)
            } catch (e: InterruptedException) {
                return
            } catch (e: Exception) {
                if (!w.on) return
                Log.i(PartyWatch.TAG, "lost it (${e.javaClass.simpleName}: ${e.message}); again in ${wait / 1000} s")
                // One that had been up a while is a dropped connection, not a server that is away.
                if (SystemClock.elapsedRealtime() - started > WAIT_MAX) wait = WAIT_MIN
                try {
                    Thread.sleep(wait)
                } catch (_: InterruptedException) {
                    return
                }
                wait = (wait * 2).coerceAtMost(WAIT_MAX)
            }
        }
    }

    private fun <T> get(w: Watch, path: String, readTimeout: Int, read: (HttpURLConnection) -> T): T {
        val c = URL(w.server.url + path).openConnection() as HttpURLConnection
        c.connectTimeout = 15_000
        c.readTimeout = readTimeout
        c.setRequestProperty("Authorization", "Bearer ${w.server.token}")
        w.open = c
        try {
            if (c.responseCode != 200) error("HTTP ${c.responseCode}")
            return read(c)
        } finally {
            w.open = null
            c.disconnect()
        }
    }

    private fun newest(w: Watch): Long =
        get(w, "/notifications/wait", 30_000) { c -> JSONObject(c.inputStream.bufferedReader().use { it.readText() }).optLong("last_id", 0) }

    private fun stream(w: Watch, after: Long) = get(w, "/notifications/stream?after=$after&beat=$BEAT", (BEAT + 90) * 1000) { c ->
        var last = after
        c.inputStream.bufferedReader().useLines { lines ->
            for (line in lines) {
                if (!w.on) break
                if (line.isBlank()) continue
                val n = JSONObject(line)
                if (n.has("beat")) {
                    // Also when the server counts from an earlier place again (a restored database).
                    last = n.optLong("last_id", last)
                    PartyWatch.setLastId(this, w.server, last)
                    continue
                }
                val id = n.optLong("id", 0)
                if (id <= last) continue
                // Its packet woke the phone: keep it awake until the notification is up.
                val lock = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "party:note")
                lock.acquire(10_000)
                try {
                    show(n, id)
                    last = id
                    PartyWatch.setLastId(this, w.server, id)
                } finally {
                    runCatching { lock.release() }
                }
            }
        }
    }

    private fun show(n: JSONObject, id: Long) {
        val ok = n.optBoolean("ok", true)
        val name = n.optString("loop_name")
        val body = n.optString("body")
        val number = (id % Int.MAX_VALUE).toInt()
        val chat = if (n.isNull("chat_id")) "" else n.optString("chat_id")
        val tap = Intent(this, MainActivity::class.java)
            .setAction(Intent.ACTION_VIEW)
            .setData(PartyWatch.link(n.optString("loop_id"), name, chat))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        val created = n.optDouble("created_at", 0.0)
        val note = NotificationCompat.Builder(this, if (ok) PartyWatch.NEWS_CHANNEL else PartyWatch.TROUBLE_CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_party)
            .setColor(if (ok) ACCENT else TROUBLE)
            .setContentTitle(n.optString("title").ifEmpty { name.ifEmpty { "Party" } })
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setContentIntent(PendingIntent.getActivity(this, number, tap, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
            .setAutoCancel(true)
            // Its own group, or Android bundles it with the service's.
            .setGroup(PartyWatch.NOTE_TAG)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(if (ok) NotificationCompat.CATEGORY_STATUS else NotificationCompat.CATEGORY_ERROR)
            .apply { if (created > 0) setWhen((created * 1000).toLong()).setShowWhen(true) }
            .build()
        try {
            NotificationManagerCompat.from(this).notify(PartyWatch.NOTE_TAG, number, note)
        } catch (e: SecurityException) {
            Log.w(PartyWatch.TAG, "not allowed to notify any more")
        }
    }

    companion object {
        private const val BEAT = 600
        private const val WAIT_MIN = 5_000L
        private const val WAIT_MAX = 60_000L
        private const val ACCENT = 0xFF2F5FB3.toInt()
        private const val TROUBLE = 0xFFD93025.toInt()
    }
}

/** `NativeModules.PartyWatcher` (src/notifications.ts). */
class WatcherModule(private val ctx: ReactApplicationContext) : ReactContextBaseJavaModule(ctx) {
    override fun getName() = "PartyWatcher"

    @ReactMethod
    fun connect(url: String?, token: String?) = PartyWatch.connect(ctx.applicationContext, url, token)

    @ReactMethod
    fun start(promise: Promise) = promise.resolve(PartyWatch.start(ctx.applicationContext))

    /** Whether notifications are allowed, and whether Android leaves Party its connection while the phone sleeps. */
    @ReactMethod
    fun state(promise: Promise) = promise.resolve(
        com.facebook.react.bridge.Arguments.createMap().apply {
            putBoolean("allowed", NotificationManagerCompat.from(ctx).areNotificationsEnabled())
            putBoolean("awake", ctx.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(ctx.packageName))
        },
    )

    /** Android's page of Party's notifications, where each kind is turned on or off. */
    @ReactMethod
    fun openSettings() = open(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, ctx.packageName))

    /** Android's "let it run in the background?", or once it may, the list where that is undone. */
    @ReactMethod
    fun askAwake() {
        val may = ctx.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(ctx.packageName)
        open(if (may) Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS)
             else Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:${ctx.packageName}")))
    }

    private fun open(intent: Intent) {
        runCatching { ctx.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
    }
}

/** Watch again after the phone restarted or Party was updated. */
class WatchAgainReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED || intent.action == Intent.ACTION_MY_PACKAGE_REPLACED) PartyWatch.start(ctx)
    }
}
