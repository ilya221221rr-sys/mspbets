package com.mspbets.app.ui

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.LinearLayout
import android.widget.TextView
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.mspbets.app.api.ApiException
import org.json.JSONArray
import org.json.JSONObject

/** Кейсы: открытие, инвентарь, апгрейды, коллекции. */
class CasesActivity : GameActivity() {

    override val title = "Кейсы"
    private val main = Handler(Looper.getMainLooper())
    private lateinit var tabs: LinearLayout
    private lateinit var list: RecyclerView
    private var currentTab = "cases"

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        tabs = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        val scroll = findViewById<android.widget.ScrollView>(R.id.game_state_scroll)
        list = RecyclerView(this).apply { layoutManager = LinearLayoutManager(this@CasesActivity) }
        scroll.addView(list)

        for ((key, label) in mapOf(
            "cases" to "Кейсы", "inventory" to "Инвентарь",
            "upgrade" to "Апгрейды", "collections" to "Коллекции",
        )) {
            val btn = com.google.android.material.button.MaterialButton(this).apply {
                text = label
                setOnClickListener { currentTab = key; load() }
            }
            tabs.addView(btn)
        }
        // tabs кладём под балансом — добавим в controls верхним
        val controls = findViewById<LinearLayout>(R.id.game_controls)
        controls.removeAllViews()
        controls.addView(tabs)

        load()
    }

    private fun load() {
        bg {
            try {
                val data = when (currentTab) {
                    "cases" -> JSONObject().put("_cases", app.api.casesList())
                    "inventory" -> JSONObject().put("_inv", app.api.inventory())
                    "collections" -> JSONObject().put("_coll", app.api.collections())
                    else -> JSONObject().put("_targets", app.api.upgradeTargets(emptyList()))
                }
                main.post { render(data) }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun render(d: JSONObject) {
        setBalance(app.balance)
        if (currentTab == "cases") {
            val arr = d.optJSONArray("_cases") ?: JSONArray()
            val items = (0 until arr.length()).map { i ->
                val c = arr.getJSONObject(i)
                Item("${c.optString("name", "?")} — ${c.optInt("price", 0)} PTS", c)
            }
            renderList(items) { it ->
                openCase(it.obj.optInt("id"))
            }
            setState("Кейсов: ${arr.length()}")
        } else if (currentTab == "inventory") {
            val arr = d.optJSONArray("_inv") ?: JSONArray()
            val items = (0 until arr.length()).map { i ->
                val c = arr.getJSONObject(i)
                Item("${c.optString("name", "?")} — ${c.optInt("price", 0)} PTS (inv ${c.optInt("inv_id")})", c)
            }
            renderList(items) { it ->
                sellItem(it.obj.optInt("inv_id"))
            }
            setState("Предметов: ${arr.length()}")
        } else if (currentTab == "collections") {
            val arr = d.optJSONArray("_coll")?.optJSONArray("cases") ?: JSONArray()
            val items = (0 until arr.length()).map { i ->
                val c = arr.getJSONObject(i)
                Item("${c.optString("name", "?")} — ${c.optInt("owned", 0)}/${c.optInt("total", 0)}" +
                    (if (c.optBoolean("complete", false)) " ✅" else ""), c)
            }
            renderList(items) { it ->
                val c = it.obj
                if (c.optBoolean("complete", false) && !c.optBoolean("claimed", false)) claim(c.optInt("case_id"))
                else toast("Коллекция не полна")
            }
            setState("Коллекций: ${arr.length()}")
        } else {
            setState("Апгрейды: введите id предметов инвентаря (через запятую) и id цели апгрейда.")
            button("Запросить цели") { askUpgrade() }
        }
    }

    private fun askUpgrade() {
        val etInv = android.widget.EditText(this).apply {
            hint = "inv_id через запятую, например: 1,2,3"; inputType = android.text.InputType.TYPE_CLASS_TEXT
        }
        val wrap = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; addView(etInv) }
        androidx.appcompat.app.AlertDialog.Builder(this).setTitle("Апгрейды")
            .setView(wrap)
            .setPositiveButton("Запросить") { _, _ -> doUpgrade(etInv.text.toString()) }
            .setNegativeButton("Отмена", null).show()
    }

    private fun doUpgrade(invIdsRaw: String) {
        val invIds = invIdsRaw.split(",").mapNotNull { it.trim().toIntOrNull() }
        if (invIds.isEmpty()) { toast("Введите id предметов"); return }
        bg {
            try {
                val targets = app.api.upgradeTargets(invIds)
                val arr = targets.optJSONArray("targets") ?: JSONArray()
                val items = (0 until arr.length()).map { i ->
                    val t = arr.getJSONObject(i)
                    Item("${t.optString("name", "?")} — ${t.optInt("price", 0)} PTS (${t.optInt("chance", 0)}%)", t)
                }
                main.post {
                    setState("Цели апгрейда (${arr.length()}). Нажмите на цель для апгрейда.")
                    renderList(items) { it -> upgradeTo(it.obj.optInt("id"), invIds) }
                }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun upgradeTo(targetId: Int, invIds: List<Int>) {
        bg {
            try {
                val r = app.api.upgrade(targetId, invIds)
                main.post {
                    toast(if (r.optBoolean("success", false)) "Апгрейд успешен: ${r.optJSONObject("target")?.optString("name", "?")}" else "Апгрейд провалился")
                    app.balance = r.optInt("balance", app.balance)
                    setBalance(app.balance)
                }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private data class Item(val label: String, val obj: JSONObject)

    private fun renderList(items: List<Item>, onClick: (Item) -> Unit) {
        list.adapter = object : RecyclerView.Adapter<RecyclerView.ViewHolder>() {
            override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): RecyclerView.ViewHolder {
                val v = LayoutInflater.from(parent.context).inflate(android.R.layout.simple_list_item_1, parent, false)
                return object : RecyclerView.ViewHolder(v) {}
            }

            override fun onBindViewHolder(h: RecyclerView.ViewHolder, position: Int) {
                (h.itemView as TextView).text = items[position].label
                h.itemView.setOnClickListener { onClick(items[position]) }
            }

            override fun getItemCount() = items.size
        }
    }

    private fun openCase(caseId: Int) {
        bg {
            try {
                val r = app.api.caseOpen(caseId)
                val skin = r.optJSONObject("skin")
                main.post {
                    toast("Досталось: ${skin?.optString("name", "?")} (${skin?.optString("rarity", "")})")
                    app.balance = r.optInt("balance", app.balance)
                    setBalance(app.balance)
                }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun sellItem(invId: Int) {
        bg {
            try {
                val r = app.api.inventorySell(listOf(invId))
                main.post {
                    toast(r.optString("message", "Продано"))
                    app.balance = r.optInt("balance", app.balance)
                    setBalance(app.balance)
                    load()
                }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun claim(caseId: Int) {
        bg {
            try {
                val r = app.api.collectionsClaim(caseId)
                main.post { toast("Получен бонус коллекции"); load() }
            } catch (e: ApiException) {
                main.post { toast(e.message ?: "Ошибка") }
            }
        }
    }

    private fun bg(block: () -> Unit) { Thread { block() }.start() }
}
