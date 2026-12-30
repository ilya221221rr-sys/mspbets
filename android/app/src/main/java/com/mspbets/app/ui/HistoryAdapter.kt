package com.mspbets.app.ui

import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView
import com.mspbets.app.HistoryItem
import com.mspbets.app.R

class HistoryAdapter(
    private val items: List<HistoryItem>,
    private val onCashout: (HistoryItem) -> Unit,
) : RecyclerView.Adapter<HistoryAdapter.VH>() {

    inner class VH(v: View) : RecyclerView.ViewHolder(v) {
        val title: TextView = v.findViewById(R.id.hist_title)
        val meta: TextView = v.findViewById(R.id.hist_meta)
        val status: TextView = v.findViewById(R.id.hist_status)
        val cashout: Button = v.findViewById(R.id.hist_cashout)
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): VH {
        val v = LayoutInflater.from(parent.context).inflate(R.layout.item_history, parent, false)
        return VH(v)
    }

    override fun onBindViewHolder(h: VH, position: Int) {
        val it = items[position]
        h.title.text = it.title
        h.meta.text = "${it.choiceText()} · ${it.points} PTS · кф ${String.format("%.2f", it.lockedOdds)} · ${it.createdAt.take(16).replace("T", " ")}"
        h.status.text = it.statusText()
        if (it.cashoutOffer != null && it.status == "pending") {
            h.cashout.visibility = View.VISIBLE
            h.cashout.text = "Выкуп: ${it.cashoutOffer}"
            h.cashout.setOnClickListener { onCashout(it) }
        } else {
            h.cashout.visibility = View.GONE
        }
    }

    override fun getItemCount() = items.size
}
