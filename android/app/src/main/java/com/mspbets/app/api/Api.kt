package com.mspbets.app.api

import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/**
 * Клиент API mspbets. Авторизация — заголовок X-Telegram-Init-Data: «web1.<токен>»
 * (тот же способ, что и вход на сайте через подтверждение в боте, extras/webauth.py).
 */
class Api(private val base: String) {

    var token: String? = null
        set(value) { field = value }

    private fun request(method: String, path: String, body: JSONObject? = null): JSONObject {
        val conn = (URL("$base$path").openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 15_000
            readTimeout = 20_000
            setRequestProperty("Accept", "application/json")
            setRequestProperty("User-Agent", "MspbetsApp/1.0")
            token?.let { setRequestProperty("X-Telegram-Init-Data", it) }
            if (body != null) {
                setRequestProperty("Content-Type", "application/json")
                doOutput = true
                outputStream.use { it.write(body.toString().toByteArray()) }
            }
        }
        val code = conn.responseCode
        val raw = if (code in 200..299) conn.inputStream.bufferedReader().use { it.readText() }
                  else conn.errorStream?.bufferedReader()?.use { it.readText() } ?: ""
        if (code !in 200..299) {
            val msg = try { JSONObject(raw).optString("detail", raw.ifEmpty { "HTTP $code" }) }
                    catch (_: Exception) { "HTTP $code" }
            throw ApiException(code, msg)
        }
        return if (raw.isBlank()) JSONObject() else JSONObject(raw)
    }

    fun get(path: String) = request("GET", path)
    fun getArray(path: String): JSONArray {
        val conn = (URL("$base$path").openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 15_000
            readTimeout = 20_000
            setRequestProperty("Accept", "application/json")
            setRequestProperty("User-Agent", "MspbetsApp/1.0")
            token?.let { setRequestProperty("X-Telegram-Init-Data", it) }
        }
        val code = conn.responseCode
        val raw = if (code in 200..299) conn.inputStream.bufferedReader().use { it.readText() }
                  else conn.errorStream?.bufferedReader()?.use { it.readText() } ?: ""
        if (code !in 200..299) {
            val msg = try { JSONObject(raw).optString("detail", raw.ifEmpty { "HTTP $code" }) }
                    catch (_: Exception) { "HTTP $code" }
            throw ApiException(code, msg)
        }
        return JSONArray(raw)
    }
    fun post(path: String, body: JSONObject) = request("POST", path, body)

    // ---- вход через Telegram (webauth) ----
    fun tgStart(): JSONObject = post("/api/v2/web/tg/start", JSONObject())
    fun tgPoll(code: String): JSONObject = get("/api/v2/web/tg/poll?code=$code")

    // ---- профиль / лента ----
    fun me(): JSONObject = get("/api/me")
    fun events(): JSONArray = getArray("/api/events")
    fun rating(): JSONArray = getArray("/api/rating")

    // ---- ставки ----
    fun calcWin(eventId: Int, points: Int, choice: String): JSONObject =
        post("/api/calc-win", JSONObject().put("event_id", eventId).put("points", points).put("choice", choice))

    fun predict(eventId: Int, points: Int, choice: String): JSONObject =
        post("/api/predict", JSONObject().put("event_id", eventId).put("points", points).put("choice", choice))

    fun express(amount: Int, items: List<Pair<Int, String>>): JSONObject =
        post("/api/express", JSONObject().put("amount", amount).put("items", JSONArray().also { arr ->
            items.forEach { arr.put(JSONObject().put("event_id", it.first).put("choice", it.second)) }
        }))

    fun history(): JSONArray = getArray("/api/history")

    fun cashoutOffer(kind: String, id: Int): JSONObject =
        get("/api/cashout/offer?kind=$kind&id=$id")

    fun cashout(kind: String, id: Int, expected: Int?): JSONObject {
        val b = JSONObject().put("kind", kind).put("id", id)
        if (expected != null) b.put("expected", expected)
        return post("/api/cashout", b)
    }
}

class ApiException(val code: Int, message: String) : Exception(message)
