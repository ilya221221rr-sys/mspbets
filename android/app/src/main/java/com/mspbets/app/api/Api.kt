package com.mspbets.app.api

import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/**
 * Клиент API mspbets. Авторизация — заголовок X-Telegram-Init-Data: «web1.<токен>»
 * (тот же способ, что и вход на сайте через подтверждение в боте, extras/webauth.py).
 * Охватывает все эндпоинты сайта: ставки, live, игры, соцфункции, поддержку.
 */
class Api(private val base: String) {

    var token: String? = null
        set(value) { field = value }

    private fun conn(method: String, path: String, body: JSONObject? = null): HttpURLConnection {
        val c = (URL("$base$path").openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 15_000
            readTimeout = 25_000
            setRequestProperty("Accept", "application/json")
            setRequestProperty("User-Agent", "MspbetsApp/1.0")
            token?.let { setRequestProperty("X-Telegram-Init-Data", it) }
            if (body != null) {
                setRequestProperty("Content-Type", "application/json")
                doOutput = true
                outputStream.use { it.write(body.toString().toByteArray()) }
            }
        }
        return c
    }

    private fun read(c: HttpURLConnection): String {
        val code = c.responseCode
        val raw = if (code in 200..299) c.inputStream.bufferedReader().use { it.readText() }
                  else c.errorStream?.bufferedReader()?.use { it.readText() } ?: ""
        if (code !in 200..299) {
            val msg = try { JSONObject(raw).optString("detail", raw.ifEmpty { "HTTP $code" }) }
                    catch (_: Exception) { "HTTP $code" }
            throw ApiException(code, msg)
        }
        return raw
    }

    fun get(path: String): JSONObject {
        val raw = read(conn("GET", path))
        return if (raw.isBlank()) JSONObject() else JSONObject(raw)
    }

    fun getArray(path: String): JSONArray {
        val raw = read(conn("GET", path))
        return if (raw.isBlank()) JSONArray() else JSONArray(raw)
    }

    fun post(path: String, body: JSONObject): JSONObject {
        val raw = read(conn("POST", path, body))
        return if (raw.isBlank()) JSONObject() else JSONObject(raw)
    }

    fun postEmpty(path: String): JSONObject = post(path, JSONObject())

    // ---- вход через Telegram (webauth) ----
    fun tgStart(): JSONObject = postEmpty("/api/v2/web/tg/start")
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

    // ---- markets: доп. рынки матча (фор/тотал/асн) ----
    fun marketsAvailable(): JSONArray = getArray("/api/v2/markets/available")
    fun marketEvent(eventId: Int): JSONObject = get("/api/v2/markets/event/$eventId")
    fun marketBet(eventId: Int, market: String, pick: String, amount: Int): JSONObject =
        post("/api/v2/markets/bet", JSONObject().put("event_id", eventId).put("market", market).put("pick", pick).put("amount", amount))
    fun marketMy(): JSONObject = get("/api/v2/markets/my")

    // ---- mexpress: экспресс+ ----
    fun mexpressBet(amount: Int, legs: List<MarketLeg>): JSONObject =
        post("/api/v2/mexpress/bet", JSONObject().put("amount", amount).put("legs", JSONArray().also { arr ->
            legs.forEach { leg ->
                arr.put(JSONObject().put("event_id", leg.eventId).put("market", leg.market).put("pick", leg.pick).put("odds", leg.odds))
            }
        }))
    fun mexpressMy(): JSONObject = get("/api/v2/mexpress/my")

    data class MarketLeg(val eventId: Int, val market: String, val pick: String, val odds: Double)

    // ---- live: Dota 2 ----
    fun dotaLiveList(): JSONArray = getArray("/api/v2/dotalive/list")
    fun dotaLiveMatch(mid: String): JSONObject = get("/api/v2/dotalive/match/$mid")
    fun dotaLiveCount(): JSONObject = get("/api/v2/dotalive/count")
    fun dotaBetStart(mid: String, market: String, pick: String, odds: Double, amount: Int): JSONObject =
        post("/api/v2/dotalive/bet/start", JSONObject().put("mid", mid).put("market", market).put("pick", pick).put("odds", odds).put("amount", amount))
    fun dotaBetConfirm(token: String): JSONObject =
        post("/api/v2/dotalive/bet/confirm", JSONObject().put("token", token))
    fun dotaMyBets(): JSONObject = get("/api/v2/dotalive/mybets")

    // ---- live: CS2 ----
    fun csLive(): JSONArray = getArray("/api/v2/cslive/live")
    fun csBetStart(eventId: Int, market: String, pick: String, odds: Double, amount: Int): JSONObject =
        post("/api/v2/cslive/bet/start", JSONObject().put("event_id", eventId).put("market", market).put("pick", pick).put("odds", odds).put("amount", amount))
    fun csBetConfirm(token: String): JSONObject =
        post("/api/v2/cslive/bet/confirm", JSONObject().put("token", token))
    fun csMyBets(): JSONObject = get("/api/v2/cslive/mybets")

    // ---- live: esmarkets (доп. рынки киберспорта) ----
    fun esmAvailable(): JSONObject = get("/api/v2/esm/available")
    fun esmEvent(eventId: Int): JSONObject = get("/api/v2/esm/event/$eventId")
    fun esmBet(eventId: Int, market: String, pick: String, odds: Double, amount: Int): JSONObject =
        post("/api/v2/esm/bet", JSONObject().put("event_id", eventId).put("market", market).put("pick", pick).put("odds", odds).put("amount", amount))
    fun esmBetConfirm(token: String): JSONObject =
        post("/api/v2/esm/bet/confirm", JSONObject().put("token", token))
    fun esmMyBets(): JSONObject = get("/api/v2/esm/mybets")

    // ---- crash ----
    fun crashStart(amount: Int, auto: Double?): JSONObject {
        val b = JSONObject().put("bet", amount)
        if (auto != null) b.put("auto", auto)
        return post("/api/v2/crash/start", b)
    }
    fun crashCashout(): JSONObject = postEmpty("/api/v2/crash/cashout")
    fun crashState(): JSONObject = get("/api/v2/crash/state")
    fun crashWait(round: Int): JSONObject = get("/api/v2/crash/wait?round=$round")
    fun crashRounds(): JSONArray = getArray("/api/v2/crash/rounds")

    // ---- blackjack ----
    fun bjState(): JSONObject = get("/api/v2/games/blackjack/state")
    fun bjStart(bet: Int): JSONObject = post("/api/v2/games/blackjack/start", JSONObject().put("bet", bet))
    fun bjHit(): JSONObject = postEmpty("/api/v2/games/blackjack/hit")
    fun bjStand(): JSONObject = postEmpty("/api/v2/games/blackjack/stand")
    fun bjDouble(): JSONObject = postEmpty("/api/v2/games/blackjack/double")

    // ---- cases: кейсы, инвентарь, апгрейды, коллекции ----
    fun casesList(): JSONArray = getArray("/api/v2/cases")
    fun caseOpen(caseId: Int): JSONObject = post("/api/v2/cases/open", JSONObject().put("case_id", caseId))
    fun inventory(): JSONArray = getArray("/api/v2/inventory")
    fun inventorySell(invIds: List<Int>): JSONObject =
        post("/api/v2/inventory/sell", JSONObject().put("inv_ids", JSONArray().also { arr -> invIds.forEach { arr.put(it) } }))
    fun upgradeTargets(invIds: List<Int>): JSONObject =
        get("/api/v2/upgrade/targets?inv_ids=${invIds.joinToString(",")}")
    fun upgrade(targetId: Int, invIds: List<Int>): JSONObject =
        post("/api/v2/upgrade", JSONObject().put("target_id", targetId).put("inv_ids", JSONArray().also { arr -> invIds.forEach { arr.put(it) } }))
    fun collections(): JSONArray = getArray("/api/v2/collections")
    fun collectionsClaim(caseId: Int): JSONObject =
        post("/api/v2/collections/claim", JSONObject().put("case_id", caseId))

    // ---- tower ----
    fun towerConfig(): JSONObject = get("/api/v2/tower/config")
    fun towerState(): JSONObject = get("/api/v2/tower/state")
    fun towerStart(amount: Int, level: String): JSONObject =
        post("/api/v2/tower/start", JSONObject().put("bet", amount).put("level", level))
    fun towerPick(cell: Int): JSONObject = post("/api/v2/tower/pick", JSONObject().put("cell", cell))
    fun towerCashout(): JSONObject = postEmpty("/api/v2/tower/cashout")

    // ---- nards (нарды) ----
    fun nardsState(): JSONObject = get("/api/v2/nards/state")
    fun nardsStart(amount: Int): JSONObject = post("/api/v2/nards/start", JSONObject().put("bet", amount))
    fun nardsMove(from: Int, to: Int): JSONObject = post("/api/v2/nards/move", JSONObject().put("from", from).put("to", to))
    fun nardsResign(): JSONObject = postEmpty("/api/v2/nards/resign")

    // ---- roulette (рулетка) ----
    fun rouletteConfig(): JSONObject = get("/api/v2/roulette/config")
    fun rouletteHistory(): JSONArray = getArray("/api/v2/roulette/history")
    fun rouletteSpin(bets: JSONObject): JSONObject = post("/api/v2/roulette/spin", bets)

    // ---- newgames: подарки, hilo ----
    fun ngGiftsConfig(): JSONObject = get("/api/v2/ng/gifts/config")
    fun ngGiftsOpen(amount: Int): JSONObject = post("/api/v2/ng/gifts/open", JSONObject().put("amount", amount))
    fun ngHiloState(): JSONObject = get("/api/v2/ng/hilo/state")
    fun ngHiloStart(amount: Int): JSONObject = post("/api/v2/ng/hilo/start", JSONObject().put("bet", amount))
    fun ngHiloGuess(dir: String): JSONObject = post("/api/v2/ng/hilo/guess", JSONObject().put("dir", dir))
    fun ngHiloCashout(): JSONObject = postEmpty("/api/v2/ng/hilo/cashout")

    // ---- games: миненосы, кубик, рулетка, монета ----
    fun minesState(): JSONObject = get("/api/v2/mines/state")
    fun minesStart(amount: Int): JSONObject = post("/api/v2/mines/start", JSONObject().put("bet", amount))
    fun minesReveal(index: Int): JSONObject = post("/api/v2/mines/reveal", JSONObject().put("index", index))
    fun minesCashout(): JSONObject = postEmpty("/api/v2/mines/cashout")
    fun gamesConfig(): JSONObject = get("/api/v2/games/config")
    fun gamesHistory(): JSONArray = getArray("/api/v2/games/history")
    fun gamesDice(amount: Int, direction: String, chance: Double): JSONObject =
        post("/api/v2/games/dice", JSONObject().put("bet", amount).put("direction", direction).put("chance", chance))
    fun gamesWheel(amount: Int): JSONObject = post("/api/v2/games/wheel", JSONObject().put("bet", amount))
    fun gamesCoin(bet: Int, side: String): JSONObject =
        post("/api/v2/games/coin", JSONObject().put("bet", bet).put("side", side))

    // ---- wave1 / wave2 / boss / mastery / powercards ----
    fun wave1Summary(): JSONObject = get("/api/v2/wave1/summary")
    fun wave2Summary(): JSONObject = get("/api/v2/w2/summary")
    fun wave2Sync(): JSONObject = postEmpty("/api/v2/w2/sync")
    fun bossClaim(): JSONObject = postEmpty("/api/v2/w2/boss/claim")
    fun masteryClaim(): JSONObject = postEmpty("/api/v2/w2/mastery/claim")
    fun powerCardsCatalog(): JSONObject = get("/api/v2/w2/cards/catalog")
    fun powerCardsDaily(): JSONObject = postEmpty("/api/v2/w2/cards/daily")
    fun powerCardsActivate(cardId: Int): JSONObject = post("/api/v2/w2/cards/activate", JSONObject().put("card_id", cardId))
    fun powerCardsCancel(cardId: Int): JSONObject = post("/api/v2/w2/cards/cancel", JSONObject().put("card_id", cardId))

    // ---- seasonpass ----
    fun seasonPass(): JSONObject = get("/api/v2/pass")
    fun seasonPassBrief(): JSONObject = get("/api/v2/pass/brief")
    fun seasonPassBuy(level: Int): JSONObject = post("/api/v2/pass/buy", JSONObject().put("level", level))
    fun seasonPassClaim(level: Int): JSONObject = post("/api/v2/pass/claim", JSONObject().put("level", level))

    // ---- duels (дуэли) ----
    fun duels(): JSONObject = get("/api/v2/duels")
    fun duelsCreate(bet: Int, title: String): JSONObject =
        post("/api/v2/duels/create", JSONObject().put("bet", bet).put("title", title))
    fun duelsCancel(code: String): JSONObject = post("/api/v2/duels/cancel", JSONObject().put("code", code))
    fun duelsJoin(code: String): JSONObject = post("/api/v2/duels/join", JSONObject().put("code", code))
    fun duelsPulse(): JSONObject = get("/api/v2/duels/pulse")
    fun duelsSeen(code: String): JSONObject = post("/api/v2/duels/seen", JSONObject().put("code", code))

    // ---- dailywheel / jackpot ----
    fun dailyWheel(): JSONObject = get("/api/v2/dailywheel")
    fun dailyWheelSpin(): JSONObject = postEmpty("/api/v2/dailywheel/spin")
    fun jackpot(): JSONObject = get("/api/v2/jackpot")
    fun jackpotSeen(): JSONObject = postEmpty("/api/v2/jackpot/seen")

    // ---- deposits: бонусы за пополнение ----
    fun deposits(): JSONObject = get("/api/v2/deposit")
    fun depositOpen(amount: Int): JSONObject = post("/api/v2/deposit/open", JSONObject().put("amount", amount))
    fun depositClaim(id: Int): JSONObject = post("/api/v2/deposit/claim", JSONObject().put("id", id))
    fun depositClose(id: Int): JSONObject = post("/api/v2/deposit/close", JSONObject().put("id", id))

    // ---- freebets: фрибеты ----
    fun freebets(): JSONObject = get("/api/v2/freebets")
    fun freebetUse(id: Int): JSONObject = post("/api/v2/freebets/use", JSONObject().put("id", id))

    // ---- social: профиль, квесты, достижения, реферал, турниры, фиды ----
    fun socialMe(): JSONObject = get("/api/v2/me")
    fun socialSettings(nick: String, avatar: String): JSONObject =
        post("/api/v2/profile/settings", JSONObject().put("nickname", nick).put("avatar", avatar))
    fun socialDailyClaim(): JSONObject = postEmpty("/api/v2/daily/claim")
    fun socialQuests(): JSONObject = get("/api/v2/quests")
    fun socialQuestsClaim(id: Int): JSONObject = post("/api/v2/quests/claim", JSONObject().put("id", id))
    fun socialAchievements(): JSONObject = get("/api/v2/achievements")
    fun socialLedger(): JSONObject = get("/api/v2/ledger")
    fun socialReferral(): JSONObject = get("/api/v2/referral")
    fun socialTournaments(): JSONObject = get("/api/v2/tournaments")
    fun socialTournamentsJoin(id: Int): JSONObject = post("/api/v2/tournaments/join", JSONObject().put("id", id))
    fun socialPlayer(uid: Long): JSONObject = get("/api/v2/player/$uid")
    fun socialFeed(): JSONArray = getArray("/api/v2/social/feed")
    fun socialWatch(): JSONObject = get("/api/v2/watch")
    fun socialWatchSet(uid: Long, watch: Boolean): JSONObject =
        post("/api/v2/watch", JSONObject().put("user_id", uid).put("watch", watch))

    // ---- support: чат ----
    fun supportThread(): JSONObject = get("/api/v2/support/thread")
    fun supportUnread(): JSONObject = get("/api/v2/support/unread")
    fun supportSend(text: String): JSONObject = post("/api/v2/support/send", JSONObject().put("text", text))
    fun supportHuman(): JSONObject = postEmpty("/api/v2/support/human")

    // ---- favteams: любимые команды ----
    fun favTeams(): JSONArray = getArray("/api/v2/fav")
    fun favTeamsSearch(q: String): JSONArray = getArray("/api/v2/fav/search?q=$q")
    fun favTeamsToggle(teamId: Int, name: String): JSONObject =
        post("/api/v2/fav/toggle", JSONObject().put("team_id", teamId).put("name", name))
    fun favTeamsNotify(teamId: Int, on: Boolean): JSONObject =
        post("/api/v2/fav/notify", JSONObject().put("team_id", teamId).put("on", on))

    // ---- updates: обновления ----
    fun updatesUnseen(): JSONArray = getArray("/api/v2/updates/unseen")
    fun updatesSeen(ids: List<Int>): JSONObject =
        post("/api/v2/updates/seen", JSONObject().put("ids", JSONArray().also { arr -> ids.forEach { arr.put(it) } }))
    fun updates(): JSONArray = getArray("/api/v2/updates")

    // ---- news ----
    fun dotaNews(): JSONArray = getArray("/api/dota-news")
    fun newsDetail(id: Int): JSONObject = get("/api/news-detail?id=$id")

    // ---- streams ----
    fun streamsAvailable(): JSONObject = get("/api/v2/stream/available")
    fun streamEvent(eventId: Int): JSONObject = get("/api/v2/stream/event/$eventId")

    // ---- health (админ) ----
    fun health(): JSONObject = get("/api/v2/health/status")

    // ---- analytics / askai ----
    fun analyticsMatch(eventId: Int): JSONObject = post("/api/v2/analytics/match", JSONObject().put("event_id", eventId))
    fun askaiMatches(): JSONArray = getArray("/api/v2/askai/matches")
    fun askaiBets(): JSONArray = getArray("/api/v2/askai/bets")
    fun askaiAsk(question: String): JSONObject = post("/api/v2/askai/ask", JSONObject().put("question", question))
    fun askaiChips(): JSONArray = getArray("/api/v2/askai/chips")

    // ---- betcards / betcheck / betlog / betview ----
    fun betcardsHistory(): JSONObject = get("/api/v2/betcards/history")
    fun betcardsShare(eventId: Int, choice: String, points: Int): JSONObject =
        post("/api/v2/betcards/share", JSONObject().put("event_id", eventId).put("choice", choice).put("points", points))
    fun betcardsShared(): JSONObject = get("/api/v2/betcards/shared")
    fun betcardsCopy(id: Int): JSONObject = post("/api/v2/betcards/shared/copy", JSONObject().put("id", id))
    fun betcheckSearch(q: String): JSONArray = getArray("/api/v2/betcheck/search?q=$q")
    fun betcheckEvent(eventId: Int): JSONObject = get("/api/v2/betcheck/event/$eventId")
    fun betcheckFix(eventId: Int, market: String, pick: String): JSONObject =
        post("/api/v2/betcheck/fix", JSONObject().put("event_id", eventId).put("market", market).put("pick", pick))
    fun betlogFeed(): JSONArray = getArray("/api/v2/betlog/feed")
    fun betlogCopy(id: Int): JSONObject = post("/api/v2/betlog/copy", JSONObject().put("id", id))
    fun betviewMove(id: Int): JSONObject = get("/api/v2/betview/move?id=$id")

    // ---- verify (админ: проверка аккаунта) ----
    fun verifyStatus(): JSONObject = get("/api/v2/verify/status")
    fun verifyStart(): JSONObject = postEmpty("/api/v2/verify/start")
    fun verifySubmit(payload: JSONObject): JSONObject = post("/api/v2/verify/submit", payload)
}

class ApiException(val code: Int, message: String) : Exception(message)
