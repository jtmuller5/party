package dev.party.app.widget

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.widget.RemoteViews
import dev.party.app.R

/**
 * THE NEW APP WIDGET: a box to say what app you want. A tap opens ComposeActivity with no
 * project; Send makes one (`POST /new-app`) and an agent builds the app in it. Wide it reads
 * like a search box, one cell wide it is the plus alone.
 */
class NewAppWidget : AppWidgetProvider() {
    override fun onUpdate(ctx: Context, manager: AppWidgetManager, ids: IntArray) {
        RedrawJob.afterUpdate(ctx)
        ids.forEach { draw(ctx, manager, it) }
    }

    override fun onAppWidgetOptionsChanged(ctx: Context, manager: AppWidgetManager, id: Int, options: Bundle) =
        draw(ctx, manager, id)

    private fun draw(ctx: Context, manager: AppWidgetManager, id: Int) {
        val wide = manager.getAppWidgetOptions(id).getInt(AppWidgetManager.OPTION_APPWIDGET_MIN_WIDTH, WIDE_DP)
        val v = RemoteViews(ctx.packageName, if (wide >= WIDE_DP) R.layout.widget_new_app else R.layout.widget_new_app_small)
        v.setOnClickPendingIntent(
            android.R.id.background,
            PendingIntent.getActivity(
                ctx, 2,
                Intent(ctx, ComposeActivity::class.java)
                    .putExtra(ComposeActivity.NEW, true)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            ),
        )
        manager.updateAppWidget(id, v)
    }

    companion object {
        private const val WIDE_DP = 130

        /** Until it is drawn it looks right and a tap does nothing. */
        fun redraw(ctx: Context) {
            val manager = AppWidgetManager.getInstance(ctx)
            manager.getAppWidgetIds(ComponentName(ctx, NewAppWidget::class.java)).forEach { NewAppWidget().draw(ctx, manager, it) }
        }
    }
}
