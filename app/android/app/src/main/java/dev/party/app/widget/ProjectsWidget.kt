package dev.party.app.widget

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.os.Build
import android.util.Log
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

/**
 * THE HOME SCREEN WIDGET: every project's icon in a grid that fills whatever size it is
 * given and scrolls. Nobody arranges it: it is the server's project list, so a new project
 * appears by itself. Tapping one opens ComposeActivity, a message box over the home screen.
 * How many columns is each widget's own setting (WidgetSettingsActivity).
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

    override fun onDeleted(ctx: Context, ids: IntArray) = ids.forEach { Projects.setColumns(ctx, it, 0) }

    companion object {
        /** Tiles handed over in one go; their pictures count towards the launcher's limit. */
        private const val MOST_AT_ONCE = 80

        fun ids(ctx: Context): IntArray =
            AppWidgetManager.getInstance(ctx).getAppWidgetIds(ComponentName(ctx, ProjectsWidget::class.java))

        /** Off the main thread: it reads every icon. */
        @Synchronized
        fun draw(ctx: Context, ids: IntArray = ids(ctx), problem: String? = null) {
            if (ids.isEmpty()) return
            val manager = AppWidgetManager.getInstance(ctx)
            val tiles = Projects.list(ctx)
            val items = if (Build.VERSION.SDK_INT >= 31 && tiles.size <= MOST_AT_ONCE) {
                RemoteViews.RemoteCollectionItems.Builder().setHasStableIds(true).setViewTypeCount(1).apply {
                    tiles.forEach { addItem(it.id.hashCode().toLong(), tile(ctx, it, Projects.icon(ctx, it.id))) }
                }.build()
            } else null
            for (id in ids) {
                val v = frame(ctx, id, problem)
                if (Build.VERSION.SDK_INT >= 31 && items != null) v.setRemoteAdapter(R.id.widget_grid, items)
                else @Suppress("DEPRECATION") v.setRemoteAdapter(R.id.widget_grid, Intent(ctx, ProjectsWidgetService::class.java))
                manager.updateAppWidget(id, v)
            }
            @Suppress("DEPRECATION")
            if (items == null) manager.notifyAppWidgetViewDataChanged(ids, R.id.widget_grid)
        }

        /** The widget around its tiles. */
        private fun frame(ctx: Context, id: Int, problem: String?) = RemoteViews(ctx.packageName, R.layout.widget_projects).apply {
            val columns = Projects.columns(ctx, id)
            setInt(R.id.widget_grid, "setNumColumns", if (columns > 0) columns else GridView.AUTO_FIT)
            setEmptyView(R.id.widget_grid, R.id.widget_empty)
            setTextViewText(
                R.id.widget_empty,
                when {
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
    override fun onGetViewFactory(intent: Intent): RemoteViewsFactory = Factory(applicationContext)

    private class Factory(val ctx: Context) : RemoteViewsFactory {
        private var tiles = emptyList<Tile>()
        /** Read once per change, not each time a tile scrolls into view. */
        private var icons = emptyMap<String, Bitmap?>()
        override fun onCreate() {}
        override fun onDestroy() {}
        override fun onDataSetChanged() {
            tiles = Projects.list(ctx)
            icons = tiles.associate { it.id to Projects.icon(ctx, it.id) }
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
    fun pin(promise: Promise) {
        val m = AppWidgetManager.getInstance(ctx)
        promise.resolve(
            Build.VERSION.SDK_INT >= 26 && m.isRequestPinAppWidgetSupported &&
                m.requestPinAppWidget(ComponentName(ctx, ProjectsWidget::class.java), null, null),
        )
    }
}
