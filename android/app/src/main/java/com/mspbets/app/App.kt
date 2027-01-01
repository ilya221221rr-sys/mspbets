package com.mspbets.app

import android.app.Application
import com.mspbets.app.api.Api

class App : Application() {
    lateinit var api: Api
        private set

    @Volatile
    var balance: Int = 0

    override fun onCreate() {
        super.onCreate()
        api = Api(BuildConfig.API_BASE)
        api.token = sessionStore().getString(KEY_TOKEN, null)
    }

    fun sessionStore() = getSharedPreferences("mspbets", MODE_PRIVATE)

    fun saveToken(token: String) {
        api.token = token
        sessionStore().edit().putString(KEY_TOKEN, token).apply()
    }

    fun clearToken() {
        api.token = null
        sessionStore().edit().remove(KEY_TOKEN).apply()
    }

    /** Загружает профиль и обновляет баланс. Возвращает профиль или null. */
    fun refreshMe(): org.json.JSONObject? = try {
        val me = api.me()
        balance = me.optInt("balance", balance)
        me
    } catch (_: Exception) {
        null
    }

    companion object {
        const val KEY_TOKEN = "token"
    }
}
