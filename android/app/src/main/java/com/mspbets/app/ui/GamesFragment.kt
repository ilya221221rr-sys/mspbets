package com.mspbets.app.ui

import android.content.Intent
import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import androidx.fragment.app.Fragment
import androidx.recyclerview.widget.GridLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.mspbets.app.R

/** Центральный экран «Игры» — карточки всех игр сайта. */
class GamesFragment : Fragment() {

    private val games = listOf(
        Game("🎯", "Краш", CrashActivity::class.java),
        Game("🃏", "Блэкджек", BlackjackActivity::class.java),
        Game("📦", "Кейсы", CasesActivity::class.java),
        Game("🗼", "Башня", TowerActivity::class.java),
        Game("🎲", "Нарды", NardsActivity::class.java),
        Game("🎰", "Рулетка", RouletteActivity::class.java),
        Game("⬆️", "Hi-Lo", HiloActivity::class.java),
        Game("💣", "Мины", MinesActivity::class.java),
        Game("💰", "Монета", CoinActivity::class.java),
        Game("🎲", "Кубик", DiceActivity::class.java),
        Game("🎡", "Колесо", WheelActivity::class.java),
        Game("🎁", "Подарки", GiftsActivity::class.java),
    )

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, savedInstanceState: Bundle?): View =
        inflater.inflate(R.layout.fragment_games, container, false)

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        val rv = view.findViewById<RecyclerView>(R.id.games_rv)
        rv.layoutManager = GridLayoutManager(requireContext(), 2)
        rv.adapter = GamesAdapter(games) { g ->
            startActivity(Intent(requireContext(), g.cls))
        }
    }

    data class Game(val icon: String, val name: String, val cls: Class<*>)
}
