package com.mspbets.app.ui

import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import com.mspbets.app.App
import com.mspbets.app.Event
import com.mspbets.app.ExpressCart
import com.mspbets.app.R
import com.mspbets.app.api.ApiException
import kotlinx.coroutines.*

class MatchDetailActivity : AppCompatActivity() {

    private val app: App get() = application as App
    private lateinit var event: Event
    private lateinit var winText: TextView
    private lateinit var pointsInput: EditText

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        event = intent.getSerializableExtra("event") as Event
        setContentView(R.layout.activity_match_detail)
        findViewById<TextView>(R.id.title).text = event.title
        findViewById<TextView>(R.id.league).text = event.league ?: event.sport
        findViewById<TextView>(R.id.starts).text = event.startText()
        winText = findViewById(R.id.win_text)
        pointsInput = findViewById(R.id.points_input)

        findViewById<Button>(R.id.odds1).setOnClickListener { setChoice("1") }
        findViewById<Button>(R.id.oddsx).setOnClickListener { setChoice("X") }
        findViewById<Button>(R.id.odds2).setOnClickListener { setChoice("2") }
        findViewById<Button>(R.id.calc_btn).setOnClickListener { calc() }
        findViewById<Button>(R.id.bet_btn).setOnClickListener { bet() }
        findViewById<Button>(R.id.express_btn).setOnClickListener { addToExpress() }
    }

    private var choice: String? = null

    private fun setChoice(c: String) {
        choice = c
        winText.text = ""
        findViewById<Button>(R.id.odds1).isSelected = c == "1"
        findViewById<Button>(R.id.oddsx).isSelected = c == "X"
        findViewById<Button>(R.id.odds2).isSelected = c == "2"
    }

    private fun points(): Int = pointsInput.text.toString().trim().toIntOrNull() ?: -1

    private fun calc() {
        val c = choice ?: return toast("Выберите исход")
        val p = points()
        if (p < 1) return toast("Введите сумму ≥ 1")
        lifecycleScope.launch {
            try {
                val o = app.api.calcWin(event.id, p, c)
                winText.text = "Возможный выигрыш: ${o.getInt("potential_win")} PTS"
            } catch (e: ApiException) {
                toast(e.message ?: "Ошибка")
            } catch (e: Exception) {
                toast(e.message ?: "Ошибка")
            }
        }
    }

    private fun bet() {
        val c = choice ?: return toast("Выберите исход")
        val p = points()
        if (p < 1) return toast("Введите сумму ≥ 1")
        lifecycleScope.launch {
            try {
                app.api.predict(event.id, p, c)
                toast("Ставка принята")
                finish()
            } catch (e: ApiException) {
                toast(e.message ?: "Ошибка")
            } catch (e: Exception) {
                toast(e.message ?: "Ошибка")
            }
        }
    }

    private fun addToExpress() {
        val c = choice ?: return toast("Выберите исход")
        ExpressCart.add(event.id, c)
        toast("Добавлено в экспресс")
        finish()
    }

    private fun toast(msg: String) = Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()
}
