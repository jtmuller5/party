package dev.party.app.widget

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Build
import android.util.Log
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
 *
 * It is fetched again when the app sees the list change (src/widget.ts) and every hour.
 */
class ProjectsWidget : AppWidgetProvider() {
    override fun onUpdate(ctx: Context, manager: AppWidgetManager, ids: IntArray) {
        ids.forEach { manager.updateAppWidget(it, views(ctx)) }
        val pending = goAsync()
        thread {
            // A broadcast has about ten seconds; a slower fetch carries on while it may.
            fetch(ctx.applicationContext).join(8_000)
            pending.finish()
        }
    }

    private fun views(ctx: Context) = RemoteViews(ctx.packageName, R.layout.widget_projects).apply {
        setRemoteAdapter(R.id.widget_grid, Intent(ctx, ProjectsWidgetService::class.java))
        setEmptyView(R.id.widget_grid, R.id.widget_empty)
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

    companion object {
        fun ids(ctx: Context): IntArray =
            AppWidgetManager.getInstance(ctx).getAppWidgetIds(ComponentName(ctx, ProjectsWidget::class.java))

        fun redraw(ctx: Context) {
            @Suppress("DEPRECATION")
            AppWidgetManager.getInstance(ctx).notifyAppWidgetViewDataChanged(ids(ctx), R.id.widget_grid)
        }

        /** Off the calling thread. A failed fetch keeps what shows. */
        fun fetch(ctx: Context) = thread {
            try {
                Projects.refresh(ctx) { redraw(ctx) }
            } catch (e: Exception) {
                Log.w("PartyWidget", "projects not refreshed: ${e.message}")
            }
            redraw(ctx)
        }
    }
}

class ProjectsWidgetService : RemoteViewsService() {
    override fun onGetViewFactory(intent: Intent): RemoteViewsFactory = Factory(applicationContext)

    private class Factory(val ctx: Context) : RemoteViewsFactory {
        private var tiles = emptyList<Tile>()
        override fun onCreate() {}
        override fun onDestroy() {}
        override fun onDataSetChanged() {
            tiles = Projects.list(ctx)
        }
        override fun getCount() = tiles.size
        override fun getViewAt(i: Int): RemoteViews? {
            val p = tiles.getOrNull(i) ?: return null
            return RemoteViews(ctx.packageName, R.layout.widget_project).apply {
                setTextViewText(R.id.tile_name, p.name)
                Projects.icon(ctx, p.id)?.let { setImageViewBitmap(R.id.tile_icon, it) }
                setContentDescription(R.id.tile, "Message ${p.name}")
                setOnClickFillInIntent(
                    R.id.tile,
                    Intent().putExtra(ComposeActivity.ID, p.id).putExtra(ComposeActivity.NAME, p.name),
                )
            }
        }
        override fun getLoadingView(): RemoteViews? = null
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
            if (url == null) ProjectsWidget.redraw(app)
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
