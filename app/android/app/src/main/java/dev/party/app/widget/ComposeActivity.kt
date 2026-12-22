package dev.party.app.widget

import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.widget.EditText
import android.widget.ImageView
import android.widget.TextView
import android.widget.Toast
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.widget.doAfterTextChanged
import dev.party.app.MainActivity
import dev.party.app.R
import java.net.SocketTimeoutException
import kotlin.concurrent.thread

/**
 * A MESSAGE TO ONE PROJECT, over the home screen: the widget's tap. A box with the keyboard
 * up and Send, which starts a new chat in the project (the server's default model) and
 * closes. Plain Android, not React Native, so it is there at once. The arrow carries on in
 * Party's own new chat, for a picture or another model.
 *
 * Opened by the New app widget it has no project: Send asks the server to make one from the
 * words, and an agent builds the app there.
 */
class ComposeActivity : Activity() {
    private lateinit var box: EditText
    private lateinit var id: String

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        val making = intent.getBooleanExtra(NEW, false)
        id = if (making) NEW_DRAFT else intent.getStringExtra(ID) ?: return finish()
        val name = if (making) getString(R.string.new_app) else intent.getStringExtra(NAME) ?: id
        // Any tap on a widget is a good time to bring the project list up to date.
        if (ProjectsWidget.ids(this).isNotEmpty()) ProjectsWidget.fetch(applicationContext)
        WindowCompat.setDecorFitsSystemWindows(window, false)
        setContentView(R.layout.compose)
        ViewCompat.setOnApplyWindowInsetsListener(findViewById(R.id.compose_root)) { v, insets ->
            val i = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.ime() or
                    WindowInsetsCompat.Type.displayCutout(),
            )
            v.setPadding(i.left, i.top, i.right, i.bottom)
            WindowInsetsCompat.CONSUMED
        }
        findViewById<View>(R.id.compose_root).setOnClickListener { finish() }
        findViewById<TextView>(R.id.compose_name).text = name
        findViewById<ImageView>(R.id.compose_icon).apply {
            if (making) setImageResource(R.drawable.new_app_icon) else setImageBitmap(Projects.icon(context, this@ComposeActivity.id))
        }

        val send = findViewById<View>(R.id.compose_send)
        val busy = findViewById<View>(R.id.compose_busy)
        val open = findViewById<View>(R.id.compose_open)
        val error = findViewById<TextView>(R.id.compose_error)
        box = findViewById(R.id.compose_text)
        if (making) {
            open.visibility = View.GONE
            box.setHint(R.string.new_app_hint)
        }
        fun ready() {
            send.isEnabled = box.text.isNotBlank()
            send.alpha = if (send.isEnabled) 1f else 0.4f
        }
        box.doAfterTextChanged { ready() }
        box.setText(state?.getString(TEXT) ?: Projects.draft(this, id))
        box.setSelection(box.text.length)
        box.requestFocus()
        ready()

        open.setOnClickListener {
            val link = Uri.parse("party://new/${Uri.encode(id)}?text=${Uri.encode(box.text.toString())}")
            startActivity(Intent(Intent.ACTION_VIEW, link, this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            box.setText("")
            finish()
        }
        send.setOnClickListener {
            val text = box.text.toString().trim()
            error.visibility = View.GONE
            send.visibility = View.INVISIBLE
            busy.visibility = View.VISIBLE
            box.isEnabled = false
            open.isEnabled = false
            // Kept until the server has it, even if this sheet is closed meanwhile.
            Projects.saveDraft(this, id, text)
            val app = applicationContext
            thread {
                var done = "Sent to $name"
                val failed = try {
                    if (making) {
                        done = "Building ${Projects.create(app, text)}. Coming to this phone."
                        // Its tile is there at once; its icon when the agent has drawn it.
                        ProjectsWidget.fetch(app)
                    } else Projects.send(app, id, text)
                    null
                } catch (e: CallFailed) {
                    e.message
                } catch (e: SocketTimeoutException) {
                    "No answer from the server. Check Chats in Party before sending again."
                } catch (e: Exception) {
                    "Cannot reach the server"
                }
                Handler(Looper.getMainLooper()).post {
                    if (failed == null) {
                        Projects.saveDraft(app, id, "")
                        box.setText("")
                        Toast.makeText(app, done, if (making) Toast.LENGTH_LONG else Toast.LENGTH_SHORT).show()
                        finish()
                    } else if (isFinishing || isDestroyed) {
                        Toast.makeText(app, if (making) "App not started: $failed" else "Not sent to $name: $failed", Toast.LENGTH_LONG).show()
                    } else {
                        error.text = failed
                        error.visibility = View.VISIBLE
                        send.visibility = View.VISIBLE
                        busy.visibility = View.GONE
                        box.isEnabled = true
                        open.isEnabled = true
                        box.requestFocus()
                    }
                }
            }
        }
    }

    override fun onSaveInstanceState(out: Bundle) {
        super.onSaveInstanceState(out)
        if (::box.isInitialized) out.putString(TEXT, box.text.toString())
    }

    override fun onPause() {
        super.onPause()
        if (::box.isInitialized) Projects.saveDraft(this, id, box.text.toString())
    }

    companion object {
        const val ID = "project_id"
        const val NAME = "project_name"
        /** True from the New app widget, in place of a project. */
        const val NEW = "new_app"
        private const val NEW_DRAFT = "+new"
        private const val TEXT = "text"
    }
}
