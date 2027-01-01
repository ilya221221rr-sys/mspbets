package com.mspbets.app.ui

import android.content.Intent
import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.TextView
import android.widget.Toast
import androidx.fragment.app.Fragment
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.mspbets.app.App
import com.mspbets.app.R
import com.mspbets.app.api.ApiException
import com.mspbets.app.parseRating
import kotlinx.coroutines.launch

class ProfileFragment : Fragment() {

    private val app: App get() = requireActivity().application as App
    private lateinit var balanceText: TextView
    private lateinit var nameText: TextView
    private lateinit var rv: RecyclerView
    private val ratings = mutableListOf<com.mspbets.app.RatingItem>()

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, savedInstanceState: Bundle?): View =
        inflater.inflate(R.layout.fragment_profile, container, false)

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        balanceText = view.findViewById(R.id.balance_text)
        nameText = view.findViewById(R.id.name_text)
        rv = view.findViewById(R.id.rating_rv)
        rv.layoutManager = LinearLayoutManager(requireContext())
        rv.adapter = RatingAdapter(ratings)
        view.findViewById<Button>(R.id.logout_btn).setOnClickListener { logout() }
        view.findViewById<Button>(R.id.social_btn).setOnClickListener {
            startActivity(Intent(requireContext(), SocialActivity::class.java))
        }
        load()
    }

    override fun onResume() {
        super.onResume()
        load()
    }

    private fun load() {
        lifecycleScope.launch {
            try {
                val me = app.api.me()
                nameText.text = "${me.optString("first_name")} @${me.optString("username")}"
                balanceText.text = "${me.getInt("balance")} PTS"
                val arr = app.api.getArray("/api/rating")
                ratings.clear()
                ratings.addAll(parseRating(arr))
                rv.adapter?.notifyDataSetChanged()
            } catch (e: ApiException) {
                if (e.code == 401) {
                    startActivity(Intent(requireContext(), LoginActivity::class.java))
                    requireActivity().finish()
                } else toast(e.message ?: "Ошибка")
            } catch (e: Exception) {
                toast(e.message ?: "Ошибка")
            }
        }
    }

    private fun logout() {
        app.clearToken()
        startActivity(Intent(requireContext(), LoginActivity::class.java))
        requireActivity().finish()
    }

    private fun toast(msg: String) = Toast.makeText(requireContext(), msg, Toast.LENGTH_SHORT).show()
}
