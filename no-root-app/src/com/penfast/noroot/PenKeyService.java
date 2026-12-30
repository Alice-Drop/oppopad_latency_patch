package com.penfast.noroot;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.AccessibilityServiceInfo;
import android.content.Intent;
import android.database.ContentObserver;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.Settings;
import android.util.Log;
import android.view.KeyEvent;
import android.view.accessibility.AccessibilityEvent;

/**
 * 免 root 方案的按键监听服务（v1.1 起无需任何权限，不写系统设置）。
 *
 * 通过无障碍服务的“按键事件过滤”(FLAG_REQUEST_FILTER_KEY_EVENTS) 监听硬件按键；
 * 手写笔笔身按键（OPPO Pencil 3 等）上报 Linux KEY_F21 (scanCode=191)。
 *
 * 只有当 Settings.Global "ipe_pencil_single_click" == 0（由电脑端工具/ adb shell 设置）时
 * 才在按下瞬间发送 com.oplus.ipemanager.action.PENCIL_SINGLE_CLICK 广播。
 * 该值为 0 时，系统 EventManager 原本“等抬起 + 200ms 再广播”的单击路径已被关闭，
 * 因此一次按键只会切换一次。动作编号取自 Settings.Global "penfast_action"（默认 1）。
 */
public class PenKeyService extends AccessibilityService {

    private static final String TAG = "PenFast";
    public static final String ACTION = "com.oplus.ipemanager.action.PENCIL_SINGLE_CLICK";
    public static final String PERM = "com.oplus.ipemanager.permission.receiver.DOUBLE_CLICK";
    public static final String SETTING = "ipe_pencil_single_click";
    public static final String ACTION_SETTING = "penfast_action";
    private static final int SCANCODE_KEY_F21 = 191;
    private static final long DEBOUNCE_MS = 30;

    private volatile boolean mActive = false;
    private volatile int mAction = 1;
    private long mLastDownMs = 0;
    private ContentObserver mObserver;

    @Override
    protected void onServiceConnected() {
        super.onServiceConnected();
        try {
            AccessibilityServiceInfo info = getServiceInfo();
            if (info != null) {
                info.flags |= AccessibilityServiceInfo.FLAG_REQUEST_FILTER_KEY_EVENTS;
                setServiceInfo(info);
            }
        } catch (Throwable t) {
            Log.w(TAG, "setServiceInfo failed", t);
        }
        refreshState("connected");
        if (mObserver == null) {
            mObserver = new ContentObserver(new Handler(Looper.getMainLooper())) {
                @Override
                public void onChange(boolean selfChange) {
                    refreshState("setting changed");
                }

                @Override
                public void onChange(boolean selfChange, Uri uri) {
                    refreshState("setting changed");
                }
            };
            try {
                getContentResolver().registerContentObserver(
                        Settings.Global.getUriFor(SETTING), false, mObserver);
                getContentResolver().registerContentObserver(
                        Settings.Global.getUriFor(ACTION_SETTING), false, mObserver);
            } catch (Throwable t) {
                Log.w(TAG, "registerContentObserver failed", t);
            }
        }
    }

    private void refreshState(String why) {
        boolean active;
        int action;
        try {
            active = Settings.Global.getInt(getContentResolver(), SETTING, 1) == 0;
            action = Settings.Global.getInt(getContentResolver(), ACTION_SETTING, 1);
        } catch (Throwable t) {
            active = false;
            action = 1;
        }
        if (action <= 0) {
            action = 1;
        }
        mActive = active;
        mAction = action;
        Log.i(TAG, why + " active=" + active + " action=" + action);
    }

    @Override
    public boolean onKeyEvent(KeyEvent event) {
        if (!mActive || event == null) {
            return false;
        }
        if (event.getScanCode() != SCANCODE_KEY_F21 || event.getAction() != KeyEvent.ACTION_DOWN) {
            return false;
        }
        long now = SystemClock.uptimeMillis();
        if (now - mLastDownMs < DEBOUNCE_MS) {
            return false;
        }
        mLastDownMs = now;
        try {
            Intent i = new Intent(ACTION);
            i.putExtra("action", mAction);
            i.putExtra("trigger_type", "0");
            sendBroadcast(i, PERM);
            long after = SystemClock.uptimeMillis();
            Log.i(TAG, "F21 down -> broadcast action=" + mAction
                    + " send_ms=" + (after - now) + " evt_age_ms=" + (now - event.getEventTime()));
        } catch (Throwable t) {
            Log.e(TAG, "broadcast failed", t);
        }
        return false;
    }

    @Override
    public void onAccessibilityEvent(AccessibilityEvent event) {
    }

    @Override
    public void onInterrupt() {
    }

    @Override
    public boolean onUnbind(Intent intent) {
        if (mObserver != null) {
            try {
                getContentResolver().unregisterContentObserver(mObserver);
            } catch (Throwable ignored) {
            }
            mObserver = null;
        }
        Log.i(TAG, "service unbound (ipe_pencil_single_click unchanged; use PC tool to restore)");
        return super.onUnbind(intent);
    }
}
