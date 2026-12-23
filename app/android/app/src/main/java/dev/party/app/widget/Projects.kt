package dev.party.app.widget

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.Rect
import android.graphics.RectF
import android.graphics.Typeface
import android.net.Uri
import android.provider.Settings
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

/** One project as the widget shows it. [drawn] is what its saved icon was made from. */
data class Tile(val id: String, val name: String, val drawn: String)

/** What the server said when it refused, or why it was not reached. */
class CallFailed(message: String, val status: Int) : Exception(message)

/**
 * WHAT THE HOME SCREEN KNOWS, without React Native running: the server and its token (the
 * app hands them over, src/widget.ts), and the projects with their icons, kept in files so
 * the widget draws at once and offline. `refresh` fetches them from the server.
 */
object Projects {
    private const val PREFS = "widget"
    private const val AT_ONCE = 6

    /** Icons are kept large enough for a few wide columns; the widget scales them down to its own. */
    private var iconPx = 256
    private fun measure(ctx: Context) {
        iconPx = (112 * ctx.resources.displayMetrics.density).toInt().coerceIn(160, 384)
    }
    private val PALETTE =
        listOf("#3b82f6", "#22c55e", "#ef4444", "#f59e0b", "#a855f7", "#14b8a6", "#ec4899", "#6366f1")

    private fun prefs(ctx: Context) = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
    private fun listFile(ctx: Context) = File(ctx.filesDir, "widget/projects.json")
    private fun iconFile(ctx: Context, id: String) = File(ctx.filesDir, "widget/icons/${Uri.encode(id)}.png")

    /** The server to use; null forgets it and everything shown from it. */
    @Synchronized
    fun connect(ctx: Context, url: String?, token: String?) {
        val p = prefs(ctx)
        if (p.getString("url", null) != url) {
            File(ctx.filesDir, "widget").deleteRecursively()
            p.edit().apply { p.all.keys.filterNot { it.startsWith("columns.") }.forEach(::remove) }.commit()
        }
        if (url != null) p.edit().putString("url", url).putString("token", token ?: "").commit()
    }

    /** A widget's own column count; 0 fits as many as its width holds. */
    fun columns(ctx: Context, widgetId: Int): Int = prefs(ctx).getInt("columns.$widgetId", 0)
    fun setColumns(ctx: Context, widgetId: Int, n: Int) {
        val e = prefs(ctx).edit()
        if (n == 0) e.remove("columns.$widgetId") else e.putInt("columns.$widgetId", n)
        e.apply()
    }

    // A message not sent yet, kept per project: leaving the compose sheet loses nothing.
    fun draft(ctx: Context, id: String): String = prefs(ctx).getString("draft.$id", "") ?: ""
    fun saveDraft(ctx: Context, id: String, text: String) {
        val e = prefs(ctx).edit()
        if (text.isBlank()) e.remove("draft.$id") else e.putString("draft.$id", text)
        e.apply()
    }

    fun list(ctx: Context): List<Tile> = try {
        val a = JSONArray(listFile(ctx).readText())
        (0 until a.length()).map { i ->
            a.getJSONObject(i).let { Tile(it.getString("id"), it.getString("name"), it.optString("drawn")) }
        }
    } catch (e: Exception) {
        emptyList()
    }

    /** The project's saved icon, no larger than [px] a side. */
    fun icon(ctx: Context, id: String, px: Int = Int.MAX_VALUE): Bitmap? {
        val full = BitmapFactory.decodeFile(iconFile(ctx, id).path) ?: return null
        return if (full.width <= px) full else Bitmap.createScaledBitmap(full, px, px, true)
    }

    /** The icon size a widget was last drawn with. */
    fun drawnPx(ctx: Context, widgetId: Int): Int = prefs(ctx).getInt("px.$widgetId", 0)
    fun setDrawnPx(ctx: Context, widgetId: Int, px: Int) {
        val e = prefs(ctx).edit()
        if (px == 0) e.remove("px.$widgetId") else e.putInt("px.$widgetId", px)
        e.apply()
    }

    /** What the last draw was, told to the server with the next fetch (its access log keeps it). */
    fun drew(ctx: Context, what: String) = prefs(ctx).edit().putString("drew", what).apply()

    /** True once for each build of the app and each start of the phone. */
    fun settling(ctx: Context): Boolean {
        val build = ctx.packageManager.getPackageInfo(ctx.packageName, 0).lastUpdateTime
        val boot = Settings.Global.getInt(ctx.contentResolver, Settings.Global.BOOT_COUNT, 0)
        val now = "$build.$boot"
        if (prefs(ctx).getString("settled", "") == now) return false
        prefs(ctx).edit().putString("settled", now).apply()
        return true
    }

    /**
     * Blocking. The projects as the app's grid has them by default: pinned, then by name.
     * [changed] is called when there is something new to show: the list at once, with
     * letters for pictures still to come, then the pictures.
     */
    @Synchronized
    fun refresh(ctx: Context, changed: () -> Unit) {
        measure(ctx)
        val got = JSONArray(String(call(ctx, "GET", "/projects?widget=${Uri.encode(prefs(ctx).getString("drew", ""))}")))
        val shown = (0 until got.length()).map { got.getJSONObject(it) }
            .filter { !it.optBoolean("archived") && !it.optBoolean("missing") }
            .sortedWith(compareBy({ !it.optBoolean("pinned") }, { it.getString("name").lowercase() }))
        val before = list(ctx)
        val had = before.associateBy { it.id }
        val waiting = mutableListOf<Pair<Int, JSONObject>>()
        val tiles = shown.mapIndexed { i, p ->
            val id = p.getString("id")
            val name = p.getString("name")
            val want = face(p)
            val same = had[id]?.drawn == want && iconFile(ctx, id).exists()
            if (!same && version(p).isNotEmpty()) {
                waiting += i to p
                // Its letters until the picture comes, or the picture it had.
                if (!iconFile(ctx, id).exists()) saveIcon(ctx, id, draw(id, name, p.optString("color"), null))
                return@mapIndexed Tile(id, name, "")
            }
            if (!same) saveIcon(ctx, id, draw(id, name, p.optString("color"), null))
            Tile(id, name, want)
        }.toMutableList()
        if (tiles != before) save(ctx, tiles)
        (had.keys - tiles.map { it.id }.toSet()).forEach { iconFile(ctx, it).delete() }
        if (tiles != before || !fetched(ctx)) {
            prefs(ctx).edit().putBoolean("fetched", true).commit()
            changed()
        }
        if (waiting.isEmpty()) return
        val pool = Executors.newFixedThreadPool(AT_ONCE)
        val came = try {
            waiting.map { (i, p) ->
                pool.submit<Boolean> {
                    val id = tiles[i].id
                    // One that does not come is asked for again next time.
                    val picture = try {
                        decode(call(ctx, "GET", "/projects/${Uri.encode(id)}/icon?size=$iconPx&v=${Uri.encode(version(p))}"))
                    } catch (e: Exception) {
                        null
                    }
                    if (picture != null) saveIcon(ctx, id, draw(id, tiles[i].name, p.optString("color"), picture))
                    picture != null
                }
            }.map { it.get() }
        } finally {
            pool.shutdown()
        }
        waiting.forEachIndexed { k, (i, p) -> if (came[k]) tiles[i] = tiles[i].copy(drawn = face(p)) }
        if (came.any { it }) {
            save(ctx, tiles)
            changed()
        }
    }

    /** Whether this server's list has ever come: an empty one is then really empty. */
    fun fetched(ctx: Context) = prefs(ctx).getBoolean("fetched", false)
    fun connected(ctx: Context) = prefs(ctx).getString("url", null) != null

    private fun version(p: JSONObject) = if (p.isNull("icon")) "" else p.optString("icon")
    private fun face(p: JSONObject) = "${version(p)}|${p.optString("color")}|${initials(p.getString("name"))}|$iconPx"

    private fun saveIcon(ctx: Context, id: String, bmp: Bitmap) {
        val f = iconFile(ctx, id)
        f.parentFile?.mkdirs()
        val tmp = File(f.path + ".part")
        tmp.outputStream().use { bmp.compress(Bitmap.CompressFormat.PNG, 100, it) }
        tmp.renameTo(f)
    }

    private fun save(ctx: Context, tiles: List<Tile>) {
        val out = JSONArray()
        tiles.forEach { out.put(JSONObject().put("id", it.id).put("name", it.name).put("drawn", it.drawn)) }
        val f = listFile(ctx)
        f.parentFile?.mkdirs()
        val tmp = File(f.path + ".part")
        tmp.writeText(out.toString())
        tmp.renameTo(f)
    }

    /** Blocking. A new chat in the project whose first message is [text]; its turn starts. */
    fun send(ctx: Context, projectId: String, text: String) {
        call(ctx, "POST", "/chats", JSONObject().put("project_id", projectId).put("text", text))
    }

    /** Blocking. A new project made from [text]: the server names it and starts building.
     * Its name. */
    fun create(ctx: Context, text: String): String =
        JSONObject(String(call(ctx, "POST", "/new-app", JSONObject().put("text", text))))
            .getJSONObject("project").getString("name")

    private fun call(ctx: Context, method: String, path: String, body: JSONObject? = null): ByteArray {
        val url = prefs(ctx).getString("url", null) ?: throw CallFailed("Open Party to connect first", 0)
        val c = URL(url + path).openConnection() as HttpURLConnection
        c.connectTimeout = 6_000
        c.readTimeout = 15_000
        c.requestMethod = method
        c.setRequestProperty("Authorization", "Bearer ${prefs(ctx).getString("token", "")}")
        try {
            if (body != null) {
                c.doOutput = true
                c.setRequestProperty("Content-Type", "application/json")
                c.outputStream.use { it.write(body.toString().toByteArray()) }
            }
            val status = c.responseCode
            if (status in 200..299) return c.inputStream.use { it.readBytes() }
            if (status == 401 || status == 403) throw CallFailed("The server refused the token", status)
            val said = c.errorStream?.use { String(it.readBytes()) } ?: ""
            val why = try { JSONObject(said).optString("detail") } catch (e: Exception) { "" }
            throw CallFailed(why.ifEmpty { "Failed ($status)" }, status)
        } catch (e: IOException) {
            c.disconnect()
            throw e
        }
        // Read to its end and not disconnected: the next call reuses the connection.
    }

    private fun decode(bytes: ByteArray): Bitmap? {
        val o = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, o)
        var sample = 1
        while (minOf(o.outWidth, o.outHeight) / (sample * 2) >= iconPx) sample *= 2
        return BitmapFactory.decodeByteArray(bytes, 0, bytes.size, BitmapFactory.Options().apply { inSampleSize = sample })
    }

    /** The project's face, as src/units/ProjectIcon.tsx draws it. */
    private fun draw(id: String, name: String, color: String, picture: Bitmap?): Bitmap {
        val size = iconPx.toFloat()
        val out = Bitmap.createBitmap(iconPx, iconPx, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(out)
        val paint = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)
        val round = RectF(0f, 0f, size, size)
        val radius = size * 0.225f
        paint.color = if (picture != null) Color.WHITE else tileColor(id, color)
        canvas.drawRoundRect(round, radius, radius, paint)
        if (picture != null) {
            canvas.clipPath(Path().apply { addRoundRect(round, radius, radius, Path.Direction.CW) })
            val side = minOf(picture.width, picture.height)
            val x = (picture.width - side) / 2
            val y = (picture.height - side) / 2
            canvas.drawBitmap(picture, Rect(x, y, x + side, y + side), round, paint)
        } else {
            paint.color = Color.WHITE
            paint.textSize = size * 0.4f
            paint.typeface = Typeface.DEFAULT_BOLD
            paint.textAlign = Paint.Align.CENTER
            canvas.drawText(initials(name), size / 2, size / 2 - (paint.ascent() + paint.descent()) / 2, paint)
        }
        return out
    }

    private fun initials(name: String): String {
        val words = name.split(Regex("[\\s\\-_./]+")).filter { it.isNotEmpty() }
        val letters = if (words.size > 1) "${words[0][0]}${words[1][0]}" else (words.firstOrNull() ?: "?").take(1)
        return letters.uppercase()
    }

    private fun tileColor(id: String, color: String): Int {
        if (Regex("^#[0-9a-fA-F]{6}$").matches(color)) return Color.parseColor(color)
        var h = 0u
        for (c in id) h = h * 31u + c.code.toUInt()
        return Color.parseColor(PALETTE[(h % PALETTE.size.toUInt()).toInt()])
    }
}
