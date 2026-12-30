package com.mspbets.app

import org.json.JSONArray
import org.json.JSONObject

data class Event(
    val id: Int,
    val sport: String,
    val title: String,
    val status: String,
    val odds1: Double,
    val oddsX: Double,
    val odds2: Double,
    val startsAt: String?,
    val league: String?,
) : java.io.Serializable {
    fun startText(): String {
        val s = startsAt ?: return "без времени"
        return s.substring(0, 16).replace("T", " ")
    }
}

data class HistoryItem(
    val id: Int,
    val kind: String,
    val choice: String,
    val points: Int,
    val lockedOdds: Double,
    val status: String,
    val createdAt: String,
    val title: String,
    val sport: String,
    val result: String?,
    val cashoutOffer: Int?,
) {
    fun statusText(): String = when (status) {
        "pending" -> "В ожидании"
        "won" -> "Сыграла"
        "lost" -> "Не сыграла"
        "cashed" -> "Выкуплена"
        "void" -> "Возврат"
        else -> status
    }

    fun choiceText(): String = when (choice) {
        "1" -> "П1"
        "X" -> "Ничья"
        "2" -> "П2"
        "Экспресс" -> "Экспресс"
        else -> choice
    }
}

data class RatingItem(
    val userId: Long,
    val name: String,
    val username: String?,
    val balance: Int,
    val level: String,
)

fun parseEvents(arr: JSONArray): List<Event> = (0 until arr.length()).map {
    val o = arr.getJSONObject(it)
    Event(
        id = o.getInt("id"),
        sport = o.optString("sport", ""),
        title = o.getString("title"),
        status = o.getString("status"),
        odds1 = o.getDouble("odds_1"),
        oddsX = o.optDouble("odds_x", 0.0),
        odds2 = o.getDouble("odds_2"),
        startsAt = o.optString("starts_at").ifEmpty { null },
        league = o.optString("league").ifEmpty { null },
    )
}

fun parseHistory(arr: JSONArray): List<HistoryItem> = (0 until arr.length()).map {
    val o = arr.getJSONObject(it)
    HistoryItem(
        id = o.getInt("id"),
        kind = o.optString("kind", "single"),
        choice = o.optString("choice", ""),
        points = o.getInt("points"),
        lockedOdds = o.optDouble("locked_odds", 0.0),
        status = o.getString("status"),
        createdAt = o.optString("created_at"),
        title = o.optString("title"),
        sport = o.optString("sport"),
        result = o.optString("result").ifEmpty { null },
        cashoutOffer = o.optInt("cashout_offer", -1).takeIf { it >= 0 },
    )
}

fun parseRating(arr: JSONArray): List<RatingItem> = (0 until arr.length()).map {
    val o = arr.getJSONObject(it)
    RatingItem(
        userId = o.getLong("user_id"),
        name = o.optString("first_name"),
        username = o.optString("username").ifEmpty { null },
        balance = o.getInt("balance"),
        level = o.optString("level"),
    )
}

/** Состояние экспресса (общее для фрагментов). */
object ExpressCart {
    @Volatile
    var legs: MutableList<Pair<Int, String>> = mutableListOf()   // (eventId, choice)

    fun add(eventId: Int, choice: String) { legs.add(eventId to choice) }
    fun remove(eventId: Int) { legs.removeAll { it.first == eventId } }
    fun clear() { legs.clear() }
    fun copy(): List<Pair<Int, String>> = legs.toList()
}
