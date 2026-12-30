package com.mspbets.app.ui

import android.content.Intent
import android.os.Bundle
import androidx.appcompat.app.AppCompatActivity
import com.google.android.material.bottomnavigation.BottomNavigationView
import com.mspbets.app.App
import com.mspbets.app.R

class MainActivity : AppCompatActivity() {

    private val app: App get() = application as App
    private var current: String = "matches"

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (app.api.token.isNullOrEmpty()) {
            startActivity(Intent(this, LoginActivity::class.java))
            finish()
            return
        }
        setContentView(R.layout.activity_main)
        val nav = findViewById<BottomNavigationView>(R.id.bottom_nav)
        nav.setOnItemSelectedListener { item ->
            when (item.itemId) {
                R.id.tab_matches -> show("matches")
                R.id.tab_games -> show("games")
                R.id.tab_live -> show("live")
                R.id.tab_history -> show("history")
                R.id.tab_profile -> show("profile")
                R.id.tab_support -> show("support")
            }
            true
        }
        show(current)
    }

    private fun show(name: String) {
        current = name
        val fm = supportFragmentManager
        val tr = fm.beginTransaction()
        val prev = fm.findFragmentByTag("current")
        if (prev != null) tr.remove(prev)
        val frag = when (name) {
            "matches" -> MatchesFragment()
            "games" -> GamesFragment()
            "live" -> LiveFragment()
            "history" -> HistoryFragment()
            "support" -> SupportFragment()
            else -> ProfileFragment()
        }
        tr.add(R.id.fragment_container, frag, "current")
        tr.commit()
    }
}
