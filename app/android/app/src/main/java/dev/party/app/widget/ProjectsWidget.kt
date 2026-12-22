package dev.party.app.widget

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.util.Log
import android.util.SizeF
import android.widget.GridView
import android.widget.RemoteViews
import android.widget.RemoteViewsService
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import dev.party.app.MainActivity
import dev.party.app.R
import kotlin.concurrent.thread
import kotlin.math.sqrt

/**
 * THE HOME SCREEN WIDGET: every project's icon in a grid that fills whatever size it is
 * given and scrolls. Nobody arranges it: it is the server's project list, so a new project
 * appears by itself. Tapping one opens ComposeActivity, a message box over the home screen.
 * How many columns is each widget's own setting (WidgetSettingsActivity); an icon is as large
 * as its column allows.
 *
 * On Android 12 and later every tile goes to the launcher with the widget, so scrolling never
 * comes back to this process and the grid is there after a restart. Before that, and for a
 * list too long to hand over at once, the launcher asks ProjectsWidgetService tile by tile.
 *
 * It is fetched again when the app sees the list change (src/widget.ts) and every hour, and
 * drawn again only when something it shows has changed.
 */
class ProjectsWidget : AppWidgetProvider() {
    override fun onUpdate(ctx: Context, manager: AppWidgetManager, ids: IntArray) {
        val pending = goAsync()
        thread {
            try {
                draw(ctx, ids)
                // A broadcast has about ten seconds; a slower fetch carries on while it may.
                fetch(ctx.applicationContext).join(8_000)
            } finally {
                pending.finish()
            }
        }
    }

    /** Resized: the layout follows by itself, only the pictures may need to be sharper. */
    override fun onAppWidgetOptionsChanged(ctx: Context, manager: AppWidgetManager, id: Int, options: Bundle) {
        val pending = goAsync()
        thread {
            try {
                if (iconPx(ctx, id, Projects.list(ctx).size) > Projects.drawnPx(ctx, id)) draw(ctx, intArrayOf(id))
            } finally {
                pending.finish()
            }
        }
    }

    override fun onDeleted(ctx: Context, ids: IntArray) = ids.forEach {
        Projects.setColumns(ctx, it, 0)
        Projects.setDrawnPx(ctx, it, 0)
    }

    companion object {
        /** Tiles handed over in one go; their pictures count towards the launcher's limit. */
        private const val MOST_AT_ONCE = 80

        fun ids(ctx: Context): IntArray =
            AppWidgetManager.getInstance(ctx).getAppWidgetIds(ComponentName(ctx, ProjectsWidget::class.java))

        /**
         * How large to hand over a widget's icons: as wide as they are drawn (three quarters of
         * a column, res/layout/widget_project.xml) at the widest the widget gets, within half
         * of what Android lets one widget's pictures take (six bytes per screen pixel).
         */
        fun iconPx(ctx: Context, id: Int, tiles: Int): Int {
            val screen = ctx.resources.displayMetrics
            val o = AppWidgetManager.getInstance(ctx).getAppWidgetOptions(id)
            @Suppress("DEPRECATION")
            val sizes = if (Build.VERSION.SDK_INT >= 31) {
                o.getParcelableArrayList<SizeF>(AppWidgetManager.OPTION_APPWIDGET_SIZES)
            } else null
            val widest = maxOf(sizes?.maxOfOrNull { it.width.toInt() } ?: 0, o.getInt(AppWidgetManager.OPTION_APPWIDGET_MAX_WIDTH))
            val inside = (if (widest > 0) widest else 360) - 16
            val columns = Projects.columns(ctx, id).takeIf { it > 0 } ?: (inside / 68).coerceAtLeast(1)
            val drawn = inside * screen.density / columns * 0.75
            val room = sqrt(3.0 * screen.widthPixels * screen.heightPixels / (4 * tiles.coerceAtLeast(1)))
            return minOf(drawn, room).toInt().coerceAtLeast(48)
        }

        /** Off the main thread: it reads every icon. */
        @Synchronized
        fun draw(ctx: Context, ids: IntArray = ids(ctx), problem: String? = null) {
            if (ids.isEmpty()) return
            val manager = AppWidgetManager.getInstance(ctx)
            val tiles = Projects.list(ctx)
            for (id in ids) {
                val px = iconPx(ctx, id, tiles.size)
                val v = frame(ctx, id, tiles.isEmpty(), problem)
                val atOnce = Build.VERSION.SDK_INT >= 31 && tiles.size <= MOST_AT_ONCE
                if (atOnce) {
                    val items = RemoteViews.RemoteCollectionItems.Builder().setHasStableIds(true).setViewTypeCount(1)
                    tiles.forEach { items.addItem(it.id.hashCode().toLong(), tile(ctx, it, Projects.icon(ctx, it.id, px))) }
                    v.setRemoteAdapter(R.id.widget_grid, items.build())
                } else {
                    // The data makes it this widget's own: extras alone do not tell two apart.
                    val service = Intent(ctx, ProjectsWidgetService::class.java)
                        .setData(Uri.parse("party-widget://$id"))
                        .putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, id)
                    @Suppress("DEPRECATION") v.setRemoteAdapter(R.id.widget_grid, service)
                }
                manager.updateAppWidget(id, v)
                Projects.setDrawnPx(ctx, id, px)
                @Suppress("DEPRECATION")
                if (!atOnce) manager.notifyAppWidgetViewDataChanged(id, R.id.widget_grid)
            }
        }

        /** The widget around its tiles. */
        private fun frame(ctx: Context, id: Int, empty: Boolean, problem: String?) = RemoteViews(ctx.packageName, R.layout.widget_projects).apply {
            val columns = Projects.columns(ctx, id)
            setInt(R.id.widget_grid, "setNumColumns", if (columns > 0) columns else GridView.AUTO_FIT)
            setEmptyView(R.id.widget_grid, R.id.widget_empty)
            setTextViewText(
                R.id.widget_empty,
                when {
                    // Shown for a moment while the launcher puts the tiles in: say nothing.
                    !empty -> ""
                    !Projects.connected(ctx) -> ctx.getString(R.string.widget_connect)
                    Projects.fetched(ctx) -> ctx.getString(R.string.widget_empty)
                    problem != null -> ctx.getString(R.string.widget_problem, problem)
                    else -> ctx.getString(R.string.widget_loading)
                },
            )
            setOnClickPendingIntent(
                R.id.widget_empty,
                PendingIntent.getActivity(
                    ctx, 0,
                    Intent(ctx, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
                ),
            )
            // Mutable because each tile fills in its own project; the target is named, so
            // nothing else can be started with it.
            val mutable = if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
            setPendingIntentTemplate(
                R.id.widget_grid,
                PendingIntent.getActivity(
                    ctx, 1,
                    Intent(ctx, ComposeActivity::class.java)
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK),
                    PendingIntent.FLAG_UPDATE_CURRENT or mutable,
                ),
            )
        }

        fun tile(ctx: Context, p: Tile, icon: Bitmap?) = RemoteViews(ctx.packageName, R.layout.widget_project).apply {
            setTextViewText(R.id.tile_name, p.name)
            icon?.let { setImageViewBitmap(R.id.tile_icon, it) }
            setContentDescription(R.id.tile, "Message ${p.name}")
            setOnClickFillInIntent(
                R.id.tile,
                Intent().putExtra(ComposeActivity.ID, p.id).putExtra(ComposeActivity.NAME, p.name),
            )
        }

        /** Off the calling thread. A failed fetch keeps what shows. */
        fun fetch(ctx: Context) = thread {
            try {
                Projects.refresh(ctx) { draw(ctx) }
            } catch (e: Exception) {
                Log.w("PartyWidget", "projects not refreshed: ${e.message}")
                if (!Projects.fetched(ctx)) draw(ctx, problem = (e as? CallFailed)?.message ?: "Cannot reach the server")
            }
        }
    }
}

class ProjectsWidgetService : RemoteViewsService() {
    override fun onGetViewFactory(intent: Intent): RemoteViewsFactory =
        Factory(applicationContext, intent.getIntExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, 0))

    private class Factory(val ctx: Context, val widget: Int) : RemoteViewsFactory {
        private var tiles = emptyList<Tile>()
        /** Read once per change, not each time a tile scrolls into view. */
        private var icons = emptyMap<String, Bitmap?>()
        override fun onCreate() {}
        override fun onDestroy() {}
        override fun onDataSetChanged() {
            tiles = Projects.list(ctx)
            val px = ProjectsWidget.iconPx(ctx, widget, tiles.size)
            icons = tiles.associate { it.id to Projects.icon(ctx, it.id, px) }
        }
        override fun getCount() = tiles.size
        override fun getViewAt(i: Int): RemoteViews? = tiles.getOrNull(i)?.let { ProjectsWidget.tile(ctx, it, icons[it.id]) }
        // An empty tile while one is on its way, not the system's "Loading…".
        override fun getLoadingView() = RemoteViews(ctx.packageName, R.layout.widget_project)
        override fun getViewTypeCount() = 1
        override fun getItemId(i: Int) = tiles.getOrNull(i)?.id.hashCode().toLong()
        override fun hasStableIds() = true
    }
}

/** What the app tells the widget (src/widget.ts). */
class WidgetModule(private val ctx: ReactApplicationContext) : ReactContextBaseJavaModule(ctx) {
    override fun getName() = "PartyWidget"

    @ReactMethod
    fun connect(url: String?, token: String?) {
        val app = ctx.applicationContext
        thread {
            Projects.connect(app, url, token)
            if (url == null) ProjectsWidget.draw(app)
        }
    }

    /** The project list changed: fetch it, if a widget shows it. */
    @ReactMethod
    fun refresh() {
        val app = ctx.applicationContext
        if (ProjectsWidget.ids(app).isNotEmpty()) ProjectsWidget.fetch(app)
    }

    /** The launcher's own "Add to home screen" prompt; false when it has none. */
    @ReactMethod
    fun pin(which: String, promise: Promise) {
        val widget = if (which == "new") NewAppWidget::class.java else ProjectsWidget::class.java
        val m = AppWidgetManager.getInstance(ctx)
        promise.resolve(
            Build.VERSION.SDK_INT >= 26 && m.isRequestPinAppWidgetSupported &&
                m.requestPinAppWidget(ComponentName(ctx, widget), null, null),
        )
    }
}
