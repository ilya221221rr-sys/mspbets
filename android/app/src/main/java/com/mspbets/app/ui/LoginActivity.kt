package com.mspbets.app.ui

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.widget.Button
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import com.mspbets.app.App
import com.mspbets.app.api.ApiException
import kotlinx.coroutines.*

/**
 * Вход через Telegram: флоу extras/webauth.py (без домена и BotFather).
 * Кнопка → /api/v2/web/tg/start → ссылка t.me/<бот>?start=login_<код> →
 * подтверждение в боте → опрос /api/v2/web/tg/poll → токен «web1.<токен>».
 */
class LoginActivity : AppCompatActivity() {

    private val app: App get() = application as App
    private lateinit var status: TextView
    private lateinit var progress: ProgressBar
    private lateinit var btn: Button

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_login)
        status = findViewById(R.id.login_status)
        progress = findViewById(R.id.login_progress)
        btn = findViewById(R.id.login_btn)

        // уже есть токен — сразу в приложение
        app.api.token?.let { if (it.isNotEmpty()) { openMain(); return } }

        btn.setOnClickListener { startLogin() }
    }

    private fun startLogin() {
        btn.isEnabled = false
        progress.visibility = ProgressBar.VISIBLE
        status.text = getString(R.string.login_start)
        lifecycleScope.launch {
            try {
                val start = app.api.tgStart()
                val code = start.getString("code")
                val link = start.getString("link")
                status.text = getString(R.string.login_open_tg, link)
                // открываем Telegram — пользователь нажимает «✅ Да, войти»
                runOnUiThread {
                    try {
                        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(link)))
                    } catch (_: Exception) {
                        Toast.makeText(this@LoginActivity, "Установите Telegram", Toast.LENGTH_LONG).show()
                    }
                }
                // опрашиваем статус входа
                var attempt = 0
                while (attempt++ < 100) {
                    delay(2_000)
                    val poll = app.api.tgPoll(code)
                    val st = poll.optString("status", "pending")
                    if (st == "ok") {
                        val token = poll.getString("token")
                        app.saveToken(token)
                        status.text = getString(R.string.login_ok)
                        openMain()
                        return@launch
                    }
                    if (st == "expired" || st == "denied") {
                        throw ApiException(400, if (st == "expired") "Ссылка для входа устарела" else "Вход отменён")
                    }
                }
                throw ApiException(400, "Вход не выполнен")
            } catch (e: ApiException) {
                finishLogin(e.message ?: "Ошибка")
            } catch (e: Exception) {
                finishLogin(e.message ?: "Сеть недоступна")
            }
        }
    }

    private fun finishLogin(msg: String) {
        runOnUiThread {
            progress.visibility = ProgressBar.GONE
            btn.isEnabled = true
            status.text = msg
        }
    }

    private fun openMain() {
        runOnUiThread {
            progress.visibility = ProgressBar.GONE
            startActivity(Intent(this, MainActivity::class.java))
            finish()
        }
    }
}
