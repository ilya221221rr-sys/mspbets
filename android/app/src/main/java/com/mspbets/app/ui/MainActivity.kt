package com.mspbets.app.ui

import android.content.Intent
import android.os.Bundle
import com.google.android.material.bottomnavigation.BottomNavigationView
import com.mspbets.app.App
import com.mspbets.app.R
import androidx.appcompat.app.AppCompatActivity

class MainActivity : AppCompatActivity() {

    private val app: App get() = application as App
    private var current: String = "matches"

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // если токен пропал (сброс сеанса) — обратно на вход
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
                R.id.tab_express -> show("express")
                R.id.tab_history -> show("history")
                R.id.tab_profile -> show("profile")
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
            "express" -> ExpressFragment()
            "history" -> HistoryFragment()
            else -> ProfileFragment()
        }
        tr.add(R.id.fragment_container, frag, "current")
        tr.commit()
    }
}
