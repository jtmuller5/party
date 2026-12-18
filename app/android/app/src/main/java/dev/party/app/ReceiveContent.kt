package dev.party.app

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import android.view.View
import android.view.inputmethod.InputMethodManager
import android.webkit.MimeTypeMap
import androidx.core.view.ContentInfoCompat
import androidx.core.view.OnReceiveContentListener
import androidx.core.view.ViewCompat
import com.facebook.react.bridge.Arguments
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import com.facebook.react.bridge.UiThreadUtil
import com.facebook.react.bridge.WritableMap
import com.facebook.react.modules.core.DeviceEventManagerModule
import com.facebook.react.uimanager.UIManagerHelper
import java.io.File

/**
 * PICTURES PUT INTO A TEXT BOX: a screenshot tapped on the keyboard's strip, a GIF or a
 * sticker from the keyboard, an image dragged in. React Native's TextInput tells the
 * keyboard it takes text only, so the keyboard refuses ("this app does not support
 * images here"). `watch(tag)` puts an OnReceiveContentListener on that input, which is
 * what tells the keyboard pictures are welcome, and hands each one to JS as a
 * `ReceiveContent` event: `{tag, items: [{uri, name, mime, size}]}`.
 *
 * The picture is COPIED into the app's cache before the event: the keyboard's permission
 * to read its content:// address ends when this callback returns.
 */
class ReceiveContentModule(private val ctx: ReactApplicationContext) : ReactContextBaseJavaModule(ctx) {
    override fun getName() = "ReceiveContent"

    private val mimes = arrayOf("image/*")

    @ReactMethod
    fun watch(tag: Int) {
        attach(tag, 0)
    }

    /**
     * The JS side asks as soon as React commits, which can be a frame or two before
     * Fabric has mounted the native view; the tag resolves to nothing until then. Try
     * again on the following frame instead of giving up: a box that stays unresolved
     * never tells the keyboard it takes pictures.
     */
    private fun attach(tag: Int, attempt: Int) {
        UiThreadUtil.runOnUiThread {
            val view = resolve(tag)
            if (view == null) {
                if (attempt < 30) {
                    android.util.Log.d(TAG, "watch($tag): no view yet (attempt $attempt)")
                    android.os.Handler(android.os.Looper.getMainLooper())
                        .postDelayed({ attach(tag, attempt + 1) }, 33)
                } else {
                    android.util.Log.d(TAG, "watch($tag): no view, gave up")
                }
                return@runOnUiThread
            }
            android.util.Log.d(TAG, "watch($tag): on ${view.javaClass.simpleName} after $attempt")
            ViewCompat.setOnReceiveContentListener(view, mimes, OnReceiveContentListener { _, payload ->
                android.util.Log.d(TAG, "received ${payload.clip.description} (${payload.clip.itemCount} items)")
                val split = payload.partition { item -> item.uri != null }
                val withUris: ContentInfoCompat? = split.first
                if (withUris != null) {
                    val items = Arguments.createArray()
                    val clip = withUris.clip
                    for (i in 0 until clip.itemCount) {
                        copy(clip.getItemAt(i).uri)?.let { items.pushMap(it) }
                    }
                    if (items.size() > 0) {
                        val event = Arguments.createMap()
                        event.putInt("tag", tag)
                        event.putArray("items", items)
                        ctx.getJSModule(DeviceEventManagerModule.RCTDeviceEventEmitter::class.java)
                            .emit("ReceiveContent", event)
                    }
                }
                // Text and anything else goes on to the input as usual.
                split.second
            })
            // A box that already has the keyboard told it "text only" when it opened.
            if (view.hasFocus()) {
                (ctx.getSystemService(Context.INPUT_METHOD_SERVICE) as? InputMethodManager)?.restartInput(view)
            }
        }
    }

    @ReactMethod
    fun unwatch(tag: Int) {
        UiThreadUtil.runOnUiThread {
            resolve(tag)?.let { ViewCompat.setOnReceiveContentListener(it, null, null) }
        }
    }

    // The event emitter asks for these on a module that sends events.
    @ReactMethod fun addListener(eventName: String) {}
    @ReactMethod fun removeListeners(count: Int) {}

    private fun resolve(tag: Int): View? = try {
        UIManagerHelper.getUIManagerForReactTag(ctx, tag)?.resolveView(tag)
    } catch (e: Exception) {
        null
    }

    private fun copy(uri: Uri): WritableMap? = try {
        val resolver = ctx.contentResolver
        val mime = resolver.getType(uri) ?: "image/png"
        var name = ""
        resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
            if (c.moveToFirst() && !c.isNull(0)) name = c.getString(0)
        }
        val ext = MimeTypeMap.getSingleton().getExtensionFromMimeType(mime) ?: "png"
        if (name.isBlank()) name = "pasted-${System.currentTimeMillis()}.$ext"
        if (!name.contains('.')) name = "$name.$ext"
        val dir = File(ctx.cacheDir, "pasted").apply { mkdirs() }
        val file = File(dir, "${System.nanoTime()}-${name.replace(Regex("[^\\w.\\- ]"), "_")}")
        resolver.openInputStream(uri)?.use { input -> file.outputStream().use { input.copyTo(it) } }
        if (file.length() == 0L) null else Arguments.createMap().apply {
            putString("uri", Uri.fromFile(file).toString())
            putString("name", name)
            putString("mime", mime)
            putDouble("size", file.length().toDouble())
        }
    } catch (e: Exception) {
        null
    }

    companion object {
        const val TAG = "ReceiveContent"
    }
}
