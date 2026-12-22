package com.example.tcu.power;

import android.util.Log;

public class WakeManager {
    private static final String TAG = "POWER";
    private boolean networkReady;

    public boolean isNetworkReady() {
        Log.v(TAG, "network ready=" + networkReady);
        return networkReady;
    }

    public void onCanFrame(int id) {
        if (id == 0x3B4) {
            Log.i(TAG, "CAN wake frame 0x3B4");
        }
    }
}
