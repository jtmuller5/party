package dev.party.app.widget

import android.app.Activity
import android.appwidget.AppWidgetManager
import android.content.Intent
import android.os.Bundle
import android.view.View
import android.widget.LinearLayout
import android.widget.TextView
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import dev.party.app.R
import kotlin.concurrent.thread

/**
 * ONE WIDGET'S SETTINGS, over the home screen: the launcher opens it (long-press the widget,
 * then its settings button). The columns change behind it as they are picked.
 */
class WidgetSettingsActivity : Activity() {
    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        val id = intent.getIntExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, AppWidgetManager.INVALID_APPWIDGET_ID)
        // Closing it any way keeps the widget: every choice, and none, is a good one.
        setResult(RESULT_OK, Intent().putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, id))
        if (id == AppWidgetManager.INVALID_APPWIDGET_ID) return finish()
        WindowCompat.setDecorFitsSystemWindows(window, false)
        setContentView(R.layout.widget_settings)
        val root = findViewById<View>(R.id.settings_root)
        ViewCompat.setOnApplyWindowInsetsListener(root) { v, insets ->
            val i = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            v.setPadding(i.left, i.top, i.right, i.bottom)
            WindowInsetsCompat.CONSUMED
        }
        root.setOnClickListener { finish() }

        val row = findViewById<LinearLayout>(R.id.settings_columns)
        val app = applicationContext
        fun show(chosen: Int) = CHOICES.forEachIndexed { i, n -> row.getChildAt(i).isSelected = n == chosen }
        for (n in CHOICES) {
            val b = layoutInflater.inflate(R.layout.widget_settings_choice, row, false) as TextView
            b.text = if (n == 0) getString(R.string.columns_auto) else n.toString()
            b.contentDescription = if (n == 0) getString(R.string.columns_auto_long) else getString(R.string.columns_n, n)
            // Room for the word when the text is large and the screen narrow.
            if (n == 0) (b.layoutParams as LinearLayout.LayoutParams).weight = 1.6f
            b.setOnClickListener {
                Projects.setColumns(app, id, n)
                show(n)
                thread { ProjectsWidget.draw(app, intArrayOf(id)) }
            }
            row.addView(b)
        }
        show(Projects.columns(this, id))
    }

    companion object {
        private val CHOICES = listOf(0, 3, 4, 5, 6, 7, 8)
    }
}
