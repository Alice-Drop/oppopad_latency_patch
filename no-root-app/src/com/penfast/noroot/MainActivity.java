package com.penfast.noroot;

import android.app.Activity;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.graphics.Typeface;
import android.os.Bundle;
import android.provider.Settings;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

/**
 * 状态与引导页（v1.2：纯平板操作，无需 root、无需电脑/adb、不申请任何权限）。
 *
 * 两步：
 *   1) 在系统「手写笔」设置里把「单击按键」设为「关闭」——对应 Settings.Global
 *      ipe_pencil_single_click=0，系统 EventManager 的 200ms 延迟单击广播随之关闭；
 *   2) 在系统无障碍里开启本应用的服务——服务在 KEY_F21 按下瞬间补发
 *      PENCIL_SINGLE_CLICK 广播，实现按下即切换。
 * 若系统单击动作不是「关闭」，服务保持被动，不会与系统重复触发。
 */
public class MainActivity extends Activity {

    private static final String STYLUS_SETTINGS_ACTION = "com.android.settings.MANUFACTURER_APPLICATION_SETTING";
    private static final String IPE_PKG = "com.oplus.ipemanager";

    private TextView mStatus;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        float d = getResources().getDisplayMetrics().density;
        int pad = (int) (16 * d);

        ScrollView sv = new ScrollView(this);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(pad, pad, pad, pad);

        TextView title = new TextView(this);
        title.setText("PenFast 笔键快切（免 root · 免电脑）");
        title.setTextSize(22);
        title.setTypeface(null, Typeface.BOLD);
        root.addView(title);

        TextView desc = new TextView(this);
        desc.setText("作用：按下笔身按键的瞬间（不等抬起）就切换笔记应用的笔/橡皮，"
                + "把约 0.4 秒的切换延迟降到 10 毫秒级。\n\n"
                + "原理：系统把手写笔「单击按键」设为关闭后，原本等 200ms 判双击再发广播的路径被关闭；"
                + "本应用的无障碍服务监听硬件按键 KEY_F21，在按下瞬间替你发出同一条切换广播。"
                + "不读屏幕内容、不联网、不申请任何权限、不需要 root 或电脑。");
        desc.setTextSize(14);
        desc.setPadding(0, pad / 2, 0, pad / 2);
        root.addView(desc);

        mStatus = new TextView(this);
        mStatus.setTextSize(14);
        mStatus.setPadding(0, pad / 2, 0, pad);
        root.addView(mStatus);

        Button b1 = new Button(this);
        b1.setText("第 1 步：打开系统手写笔设置 →「单击按键」选「关闭」");
        b1.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                openStylusSettings();
            }
        });
        root.addView(b1);

        Button b2 = new Button(this);
        b2.setText("第 2 步：打开无障碍设置 → 开启「PenFast 笔键快切」");
        b2.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                try {
                    startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS));
                } catch (Throwable t) {
                    Toast.makeText(MainActivity.this, "无法打开无障碍设置", Toast.LENGTH_SHORT).show();
                }
            }
        });
        root.addView(b2);

        Button b3 = new Button(this);
        b3.setText("刷新状态");
        b3.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                refresh();
            }
        });
        root.addView(b3);

        TextView note = new TextView(this);
        note.setText("说明：\n"
                + "• 第 1 步进入「手写笔」页面后，点第一行「笔身操作 → 单击按键」，选择「关闭」（你现在若已是关闭则无需改）。\n"
                + "• 两步都完成后即长期有效（重启后仍然有效）；想恢复系统原状：把「单击按键」改回原选项并关闭无障碍服务。\n"
                + "• 如果已启用 PenFast 的 root/电脑端工具方案，不要同时开启本服务（二选一，否则会切换两次）。\n"
                + "• 也可使用电脑端工具一键完成（安装本应用 + 写设置 + 开无障碍），效果相同。");
        note.setTextSize(12);
        note.setPadding(0, pad, 0, pad);
        root.addView(note);

        sv.addView(root);
        setContentView(sv);
    }

    private void openStylusSettings() {
        Intent i = new Intent(STYLUS_SETTINGS_ACTION);
        i.setPackage(IPE_PKG);
        try {
            startActivity(i);
            Toast.makeText(this, "请点「单击按键」→ 选「关闭」后返回", Toast.LENGTH_LONG).show();
        } catch (Throwable t) {
            try {
                startActivity(new Intent(Settings.ACTION_SETTINGS));
                Toast.makeText(this, "请手动进入：设置 → 手写笔 → 单击按键 → 关闭", Toast.LENGTH_LONG).show();
            } catch (Throwable t2) {
                Toast.makeText(this, "无法打开设置，请手动进入 设置 → 手写笔", Toast.LENGTH_LONG).show();
            }
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        refresh();
    }

    private boolean isServiceEnabled() {
        String flat = Settings.Secure.getString(getContentResolver(), "enabled_accessibility_services");
        if (flat == null) {
            return false;
        }
        ComponentName cn = new ComponentName(this, PenKeyService.class);
        return flat.contains(cn.flattenToString()) || flat.contains(cn.flattenToShortString());
    }

    private void refresh() {
        int setting = -1;
        try {
            setting = Settings.Global.getInt(getContentResolver(), PenKeyService.SETTING, -1);
        } catch (Throwable ignored) {
        }
        boolean svc = isServiceEnabled();
        boolean step1 = (setting == 0);
        String s = "第 1 步（系统单击按键 = 关闭）：" + (step1 ? "已完成 ✓" : "未完成 ✗") + "\n"
                + "第 2 步（无障碍服务）：" + (svc ? "已开启 ✓" : "未开启 ✗") + "\n\n"
                + (step1 && svc
                ? "已就绪 ✓ 按下笔身按键立即切换（无需等抬起）"
                : "两步都完成后生效。\n当前 ipe_pencil_single_click = " + setting);
        mStatus.setText(s);
    }
}
