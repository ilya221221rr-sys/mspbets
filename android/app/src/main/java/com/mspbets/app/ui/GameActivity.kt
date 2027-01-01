package com.mspbets.app.ui

import android.os.Bundle
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import com.mspbets.app.App
import com.mspbets.app.R

/** Общая база для экранов игр: заголовок, баланс, область состояния, кнопки. */
abstract class GameActivity : AppCompatActivity() {

    protected val app: App get() = application as App
    protected lateinit var stateBox: LinearLayout
    protected lateinit var balanceText: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_game)
        findViewById<TextView>(R.id.game_title).text = title
        findViewById<com.google.android.material.appbar.MaterialToolbar>(R.id.game_toolbar).title = title
        stateBox = findViewById(R.id.game_state)
        balanceText = findViewById(R.id.game_balance)
        balanceText.text = "Баланс: —"
    }

    protected abstract val title: String

    protected fun setBalance(v: Int) {
        balanceText.text = "Баланс: $v PTS"
    }

    protected fun toast(msg: String) = Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()

    protected fun setState(text: String) {
        stateBox.removeAllViews()
        val t = TextView(this).apply {
            this.text = text
            setPadding(24, 24, 24, 24)
            textSize = 15f
        }
        stateBox.addView(t)
    }

    protected fun clearState() = stateBox.removeAllViews()

    private lateinit var controls: LinearLayout

    /** Добавляет кнопку в панель управления. */
    protected fun button(text: String, onClick: (() -> Unit)? = null) {
        if (!::controls.isInitialized) {
            controls = findViewById(R.id.game_controls)
        }
        val btn = com.google.android.material.button.MaterialButton(this).apply {
            this.text = text
            setOnClickListener { onClick?.invoke() }
        }
        controls.addView(btn)
    }

    protected fun betInput(hint: String): android.widget.EditText {
        val et = android.widget.EditText(this).apply {
            this.hint = hint
            this.inputType = android.text.InputType.TYPE_CLASS_NUMBER
        }
        findViewById<LinearLayout>(R.id.game_controls).addView(et)
        return et
    }
}
