package com.example.tcu.uplink;

import android.util.Log;

public class TokenManager {
    private static final String TAG = "TOKEN";
    private long expiresAt;

    public boolean refresh() {
        if (System.currentTimeMillis() < expiresAt) {
            return true;
        }
        Log.e(TAG, String.format("token refresh failed: http %d", 401));
        return false;
    }
}
