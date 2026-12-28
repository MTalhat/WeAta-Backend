package com.weata.weata

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.RingtoneManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import androidx.core.app.ActivityCompat
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    private val channelName = "com.weata.weata/notify"
    private val alertChannelId = "weata_alerts"
    private val alarmChannelId = "weata_alarm"
    private val handler = Handler(Looper.getMainLooper())
    private var pomodoroRunnable: Runnable? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        ensureChannels()
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, channelName).setMethodCallHandler { call, result ->
            when (call.method) {
                "requestPermission" -> {
                    requestNotificationPermission()
                    result.success(true)
                }
                "show" -> {
                    val id = call.argument<Int>("id") ?: 1001
                    val title = call.argument<String>("title") ?: "WeATA"
                    val body = call.argument<String>("body") ?: ""
                    val alarm = call.argument<Boolean>("alarm") ?: false
                    showNotification(id, title, body, alarm)
                    result.success(true)
                }
                "schedulePomodoro" -> {
                    val delayMs = (call.argument<Number>("delayMs") ?: 0L).toLong()
                    val title = call.argument<String>("title") ?: "Pomodoro bitti!"
                    val body = call.argument<String>("body") ?: ""
                    cancelPomodoro()
                    if (delayMs > 0L) {
                        val r = Runnable { showNotification(2001, title, body, alarm = true) }
                        pomodoroRunnable = r
                        handler.postDelayed(r, delayMs)
                    }
                    result.success(true)
                }
                "cancelPomodoro" -> {
                    cancelPomodoro()
                    result.success(true)
                }
                else -> result.notImplemented()
            }
        }
    }

    private fun cancelPomodoro() {
        pomodoroRunnable?.let { handler.removeCallbacks(it) }
        pomodoroRunnable = null
    }

    private fun requestNotificationPermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                ActivityCompat.requestPermissions(this, arrayOf(Manifest.permission.POST_NOTIFICATIONS), 100)
            }
        }
    }

    private fun ensureChannels() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val mgr = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager

        val alertSound = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION)
        val alertAttrs = AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_NOTIFICATION)
            .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
            .build()
        val alertCh = NotificationChannel(alertChannelId, "WeATA Bildirimleri", NotificationManager.IMPORTANCE_HIGH).apply {
            description = "Masa takibi, kayıp eşya eşleşmeleri ve sohbet mesajları"
            enableVibration(true)
            setSound(alertSound, alertAttrs)
        }
        mgr.createNotificationChannel(alertCh)

        val alarmSound = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)
            ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)
            ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION)
        val alarmAttrs = AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_ALARM)
            .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
            .build()
        val alarmCh = NotificationChannel(alarmChannelId, "WeATA Zamanlayıcı Alarmı", NotificationManager.IMPORTANCE_HIGH).apply {
            description = "Pomodoro odaklanma süresi bitiş alarmları"
            enableVibration(true)
            vibrationPattern = longArrayOf(0, 400, 200, 400)
            setSound(alarmSound, alarmAttrs)
        }
        mgr.createNotificationChannel(alarmCh)
    }

    private fun showNotification(id: Int, title: String, body: String, alarm: Boolean) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            return
        }
        ensureChannels()
        val intent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val piFlags = PendingIntent.FLAG_UPDATE_CURRENT or
            (if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) PendingIntent.FLAG_IMMUTABLE else 0)
        val pendingIntent = PendingIntent.getActivity(this, id, intent, piFlags)

        val channel = if (alarm) alarmChannelId else alertChannelId
        val builder = NotificationCompat.Builder(this, channel)
            .setSmallIcon(applicationInfo.icon)
            .setContentTitle(title)
            .setContentText(body)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(if (alarm) NotificationCompat.CATEGORY_ALARM else NotificationCompat.CATEGORY_MESSAGE)
            .setAutoCancel(true)
            .setContentIntent(pendingIntent)
        if (alarm) {
            builder.setVibrate(longArrayOf(0, 400, 200, 400))
        }
        NotificationManagerCompat.from(this).notify(id, builder.build())
    }
}
