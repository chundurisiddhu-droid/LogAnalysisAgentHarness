package com.example.tcu.uplink;

import android.util.Log;
import com.example.tcu.power.WakeManager;

public class UplinkScheduler {
    private static final String TAG = "UPLINK";
    private final TokenManager tokens;
    private final WakeManager wake;

    public UplinkScheduler(TokenManager tokens, WakeManager wake) {
        this.tokens = tokens;
        this.wake = wake;
    }

    public void onWake(String src) {
        Log.i(TAG, "wake received (source=" + src + ")");
        if (!wake.isNetworkReady()) {
            Log.w(TAG, "token check skipped (wake source=" + src + ")");
            return;
        }
        tokens.refresh();
        sendPending();
    }

    void sendPending() {
        Log.d(TAG, "sending pending messages");
    }
}
